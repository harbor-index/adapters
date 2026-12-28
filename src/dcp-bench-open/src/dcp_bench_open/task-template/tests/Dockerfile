FROM {verifier_image}
COPY native/ /tests/native/
COPY test.sh grade.py check_archive.py /tests/
{verifier_inputs}
WORKDIR /tests/native
CMD ["sleep", "infinity"]
