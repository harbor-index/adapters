# Respond as the tool-using assistant

Below is a conversation between a user and an AI assistant that can call tools. Write the assistant's **next message**. Follow the system message's instructions and use exactly the output format it asks for.

## Conversation

__CONVERSATION__

## How to submit

Write only the assistant's next message, in the required format. Do not add explanations or Markdown fences unless the format calls for them.

Submit it by piping it to `submit-response`:

```bash
submit-response <<'ARB_EOF'
<the assistant's next message>
ARB_EOF
```

`submit-response` prints the environment's reply. If the reply is a tool execution result that needs another assistant message (for example, an error asking you to retry), write that next message and submit it the same way. Otherwise you are done.

You cannot run the tools yourself, and you do not need to inspect any other files.
