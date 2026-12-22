"""Classify one saved render-worker event for human review. No dispatch."""
import json
import re
import sys

LIMIT = 64 * 1024
REPOSITORY = "nobutakayamauchi/render-worker"
REPOSITORY_ID = 1351060343
MARKER = "/goal ultimate loop"
INVALID = "INVALID_OR_UNSUPPORTED"


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def reject_constant(_):
    raise ValueError


def identity(user):
    login = user["login"]
    if (user["type"] != "User" or type(user["id"]) is not int or user["id"] <= 0
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", login)):
        raise ValueError
    return user["id"], login


def classify(stream, args):
    """The operator supplies the expected event type and issue number separately."""
    try:
        event, number = args
        if event not in ("issues", "issue_comment") or not re.fullmatch(r"[1-9][0-9]{0,9}", number):
            return INVALID
        raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT:
            return INVALID
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                          parse_constant=reject_constant)
        repo, issue = data["repository"], data["issue"]
        url = f"https://api.github.com/repos/{REPOSITORY}/issues/{number}"
        if (repo["full_name"] != REPOSITORY or type(repo["id"]) is not int
                or repo["id"] != REPOSITORY_ID or "pull_request" in data
                or "pull_request" in issue or issue["state"] != "open"
                or type(issue["number"]) is not int or issue["number"] != int(number)
                or issue["url"] != url):
            return INVALID

        if event == "issues":
            if data["action"] != "opened" or "comment" in data:
                return INVALID
            source = issue
        else:
            source = data["comment"]
            if (data["action"] != "created" or source["issue_url"] != url
                    or type(source["id"]) is not int or source["id"] <= 0):
                return INVALID
        if identity(data["sender"]) != identity(source["user"]):
            return INVALID
        body = source["body"]
        if not isinstance(body, str):
            return INVALID
        # Ignore everything after the marker. No message text is returned.
        if body == MARKER or body.startswith((MARKER + "\n", MARKER + "\r\n")):
            return "REVIEW_ONLY"
        return "NO_MATCH"
    except (KeyError, TypeError, ValueError, RecursionError, OSError):
        return INVALID


if __name__ == "__main__":
    result = classify(sys.stdin.buffer, sys.argv[1:])
    print(result)
    # Normal exit only means classification completed, including NO_MATCH.
    sys.exit(2 if result == INVALID else 0)
