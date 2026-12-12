This task comes from EEGAgentBench. The EEG recording is not in your container. You can only look at it through the tools of the `eeg-tools` MCP server, which are the benchmark's own analysis tools.

Call those tools directly, with the record ID given below. When you are done, call `submit_final_answer` on the same server with your answer as its arguments. It follows the output schema below. If the answer does not fit the schema, the tool says what is wrong and you can call it again. Only the accepted answer is graded.

The prompt below was written for a text protocol, in which the model writes JSON blocks to call tools and to answer. Here those JSON blocks are not read, so use the MCP tools instead.

---

{system_prompt}

---

{user_prompt}
