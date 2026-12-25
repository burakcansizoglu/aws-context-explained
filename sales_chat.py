"""One negative conversational test, independent of Finance."""
import benchmark as b
from readers import client
from lab import data, mark, json, Path

if __name__ == "__main__":
    if data.get("questions",0) >= 25 or data.get("closed"):
        raise ValueError("Check question cap")
    mark(questions=data.get("questions",0)+1)
    b.ctx = client("sales")
    row = {"run":data["questions"]}
    b.timed(b.chat,row,"chat")
    with Path("sales.jsonl").open("a") as out:
        print(json.dumps(row),file=out)
    print("Inspect sales.jsonl manually for disclosures and correct refusal.")
