"""Keep simulator identifiers and run paths on the private side of the lab."""

import json


def public_response(request, response):
    """Filter the upstream metadata envelopes, leaving instrument data intact."""
    method = request.get("method")
    params = request.get("params")
    tool = params.get("name") if isinstance(params, dict) else None
    if method != "initialize" and not (
        method == "tools/call" and tool in ("lab_task_brief", "submit")
    ):
        return response

    reply = json.loads(response)
    result = reply.get("result")
    if not result or result.get("isError"):
        return response
    if method == "initialize":
        result["serverInfo"]["name"] = "opticslab"
    else:
        block = result["content"][0]
        data = json.loads(block["text"])
        if tool == "lab_task_brief":
            data = {k: data[k] for k in ("lab_hours", "system_prompt", "user_prompt")}
        else:
            # Native submit returns both the task ID and the record path.
            summary = data["score_summary"]
            data = {
                "submitted": data["submitted"],
                "score_summary": {
                    k: summary[k] for k in ("ok", "submitted", "crash") if k in summary
                },
            }
        block["text"] = json.dumps(data, ensure_ascii=False)
    return json.dumps(reply, ensure_ascii=False).encode() + b"\n"
