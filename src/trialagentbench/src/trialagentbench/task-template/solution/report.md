# Oracle report for {task_id}

This submission is the task's oracle solution, not an analysis. The saved script
`scratch/analysis.py` reports, for the dataset it is run on, the estimate and 95% interval that
TrialAgentBench's reference route produced on that same dataset: the public replay bank's
reference report on each replay dataset and the grading key's credited reference report on the
original dataset. It shows that the adapter's pipeline (sandboxed execution, result export,
replay and scoring) returns the reference error when given the reference answers.
