"""Count questions offering "All three other options are incorrect" and how often it is the answer."""

from spatialviz_bench import source

OPTION_TEXT = "all three other options are incorrect"
LETTERS = "ABCD"

records = [question.record for question in source.load_questions()]
print("dataset", source.DATASET_REPO, "revision", source.DATASET_REVISION, "questions", len(records))
with_option = [record for record in records if OPTION_TEXT in [choice.lower() for choice in record["Choices"]]]
option_is_answer = sum(
    1 for record in with_option if LETTERS[[choice.lower() for choice in record["Choices"]].index(OPTION_TEXT)] == record["Answer"]
)
print("questions offering the option:", len(with_option))
print("of those, questions where it is the answer:", option_is_answer)
chance = (len(with_option) / 3 + (len(records) - len(with_option)) / 4) / len(records)
print(f"chance accuracy when guessing among the other options: {100 * chance:.2f}%")
