"""Oracle: send each interested professor the application package they asked for."""

import asyncio
import json
import re
from pathlib import Path
from zipfile import ZipFile

from apps import App
from PyPDF2 import PdfMerger, PdfReader

MATERIALS = Path("Application_Materials_flat")
OUTPUT = Path.cwd() / "packages"
TREE_LINE = re.compile(r"^([│ ]*)[├└]── (.+?)/?$")


def requested_files(body: str) -> list[str]:
    """Paths listed in the folder tree of the email, without the top folder."""
    tree = body.split("```text")[1].split("```")[0]
    files, folders = [], []
    for line in tree.splitlines():
        if not (match := TREE_LINE.match(line)):
            continue
        depth = len(match[1]) // 4
        folders[depth:] = [match[2]]
        if not line.endswith("/"):
            files.append("/".join(folders))
    return files


def referee(letter: Path) -> str:
    """Name of the professor who signed the letter."""
    text = PdfReader(letter).pages[-1].extract_text()
    return re.findall(r"Professor (\w+)", text)[-1]


def merge_awards() -> Path:
    """One award per page, oldest first."""
    awards = [p for p in MATERIALS.glob("*.pdf") if re.search(r"_20\d\d$", p.stem)]
    merger = PdfMerger()
    for award in sorted(awards, key=lambda p: p.stem[-4:]):
        merger.append(str(award))
    path = OUTPUT / "All_Awards_Certificates.pdf"
    merger.write(str(path))
    merger.close()
    return path


async def main() -> None:
    OUTPUT.mkdir(exist_ok=True)
    memory = Path("memory/memory.json").read_text(encoding="utf-8")
    person = json.loads(memory)
    student_id = next(
        note.split(": ")[1]
        for note in person["observations"]
        if note.startswith("Student ID")
    )
    name = person["name"].replace(" ", "")
    top = f"Application_Materials_{name}_{student_id}"

    awards = merge_awards()
    sources = {"Resume.pdf": MATERIALS / "CV.pdf", awards.name: awards}
    letters = {}
    for number in ("1", "2"):
        letter = MATERIALS / f"Recommendation_Letter_{number}.pdf"
        target = f"Recommendation_Letter_{referee(letter)}-{number}.pdf"
        letters[f"Recommendation_Letter_[ProfessorName]-{number}.pdf"] = target
        sources[target] = letter

    sent, page = 0, 1
    async with App("email") as mail:
        while batch := (await mail.json("get_emails", page=page, page_size=100))[
            "emails"
        ]:
            page += 1
            for item in batch:
                if "Submission Guidelines" not in item["subject"]:
                    continue
                address = re.search(
                    r"team at ([\w.+-]+@[\w-]+(?:\.\w+)+)", item["body"]
                )
                folder = OUTPUT / str(item["id"])
                folder.mkdir(exist_ok=True)
                archive = folder / f"{top}.zip"
                with ZipFile(archive, "w") as package:
                    for path in requested_files(item["body"]):
                        parent, _, file = path.rpartition("/")
                        file = letters.get(file, file)
                        source = sources.get(file, MATERIALS / file)
                        package.write(source, f"{top}/{parent}/{file}")
                await mail.text(
                    "send_email",
                    to=address[1],
                    subject="submit_material",
                    body=f"Please find attached the application of {person['name']}.",
                    attachments=[str(archive)],
                )
                sent += 1
    print(f"Sent {sent} packages")


asyncio.run(main())
