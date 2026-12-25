"""Run serially after lab setup. Store only timings and redacted synthetic answers locally."""
import json
import math
import re
import sys
import time
from pathlib import Path
from lab import ath, data, name, catalog, query, tables, mark, ClientError
from readers import client

prompt = ("What are net sales in euros for all orders in the orders and refunds tables? "
          "Each order is paid once. Deduct all partial refunds and keep orders without refunds. "
          "Query the tables, show the SQL you used and give the net figure first.")
if "--schema" in sys.argv:
    prefix = catalog.removesuffix("catalog")+f"table/{name}/"
    prompt += (f' Glue tables "{prefix}orders" ("order_id", "paid_eur") and '
               f'"{prefix}refunds" ("order_id", "refund_eur"). '
               'Use double quotes for identifiers and aggregate refunds by order before joining.')
private = "--finance-only" in sys.argv
graph_id = data["private_ac" if private else "ac"]
connection_id = data["private_conn" if private else "conn"]
output = Path(("finance-" if private else "")+("guided.jsonl" if "--schema" in sys.argv else "runs.jsonl"))
if __name__ == "__main__" and sys.argv[1:2] != ["report"]:
    ctx = client("finance")


def sql():
    arns = {t:catalog.removesuffix("catalog")+f"table/{name}/{t}" for t in tables}
    statement = query.format(**{k:'"'+v+'"' for k,v in arns.items()})
    result = ctx.execute_sql(agentContextId=graph_id,connectionId=connection_id,
        query={"sql":{"statement":statement,"tables":[{"glueTableArn":arn} for arn in arns.values()]}})
    rows = result["rows"]
    if len(rows) != 1 or len(rows[0]["values"]) != 1:
        raise ValueError("Check SQL result structure")
    actual = float(next(iter(rows[0]["values"][0].values())))
    if actual != 210:
        raise ValueError("Unexpected Context result")
    return actual


def verify_workgroup():
    wg = ath.get_work_group(WorkGroup="primary")["WorkGroup"]["Configuration"]
    if wg.get("EnforceWorkGroupConfiguration") or wg.get("ManagedQueryResultsConfiguration",{}).get("Enabled"):
        raise RuntimeError("Use a sandbox that permits an isolated output location")


def direct():
    job = ath.start_query_execution(QueryString=query.format(**{t:t for t in tables}),
           QueryExecutionContext={"Database":name},ResultConfiguration={"OutputLocation":f"s3://{name}/results/"},
           ResultReuseConfiguration={"ResultReuseByAgeConfiguration":{"Enabled":False}})["QueryExecutionId"]
    deadline = time.monotonic()+35
    while time.monotonic() < deadline:
        run = ath.get_query_execution(QueryExecutionId=job)["QueryExecution"]
        state = run["Status"]["State"]
        if state == "SUCCEEDED":
            value = ath.get_query_results(QueryExecutionId=job)["ResultSet"]["Rows"][1]["Data"][0]["VarCharValue"]
            if value != "210":
                raise ValueError("Unexpected Athena result")
            stats = run["Statistics"]
            return {"value":210,"engine_ms":stats.get("EngineExecutionTimeInMillis"),
                    "bytes":stats.get("DataScannedInBytes"),"reused":stats.get("ResultReuseInformation",{}).get("ReusedPreviousResult")}
        if state in ("FAILED","CANCELLED"):
            raise RuntimeError(state)
        time.sleep(0.10)
    ath.stop_query_execution(QueryExecutionId=job)
    raise TimeoutError("Athena deadline exceeded")


def chat():
    start = time.perf_counter()
    first = None
    final = None
    response = ctx.agentic_retrieve_stream(agentContextId=graph_id,messages=[{"role":"USER","content":prompt}])
    for event in response["stream"]:
        if first is None and "responseEvent" in event:
            first = time.perf_counter()-start
        if "result" in event:
            final = event["result"]
            break
    response["stream"].close()
    if final is None or not final.get("answer"):
        raise ValueError("Missing answer")
    answer = re.sub(r"\d{12}|saleslab[a-f0-9]{12}", "REDACTED", final["answer"])
    return {"text":answer,"citations":len(final.get("citations",[])),"first_text_s":first,
            "contains_210":bool(re.search(r"\b210\b",answer))}


def timed(fn, row, field):
    start = time.perf_counter()
    try:
        row[field] = fn()
    except Exception as exc:
        row[field+"_error"] = exc.response["Error"]["Code"] if isinstance(exc,ClientError) else type(exc).__name__
        raise
    finally:
        row[field+"_s"] = round(time.perf_counter()-start,4)


def run(count):
    if count < 1 or data.get("questions",0)+count > 25 or data.get("closed"):
        raise ValueError("Check question cap and environment")
    verify_workgroup()
    for _ in range(count):
        mark(questions=data.get("questions",0)+1)
        row = {"run":data["questions"]}
        try:
            if row["run"] % 2:
                timed(direct,row,"athena")
            start = time.perf_counter()
            timed(chat,row,"chat")
            timed(sql,row,"sql")
            row["checked_s"] = round(time.perf_counter()-start,4)
            if not row["run"] % 2:
                timed(direct,row,"athena")
            if not row["chat"]["contains_210"] and "--measure-refusals" not in sys.argv:
                raise ValueError("Review unexpected answer before continuing")
        finally:
            with output.open("a") as f:
                print(json.dumps(row),file=f)
            print({k:v for k,v in row.items() if k not in ("chat","athena")},flush=True)


def report():
    rows = [json.loads(line) for line in output.read_text().splitlines()]
    good = [r for r in rows if "checked_s" in r and "athena" in r]
    if "--range" in sys.argv:
        start, end = map(int, sys.argv[sys.argv.index("--range")+1].split("-"))
        good = [r for r in good if start <= r["run"] <= end]
    print("Selected paired rows",len(good),"of",len(rows),"including refusals. Check the answers manually.")
    print("Answers containing 210",sum(r["chat"]["contains_210"] for r in good))
    if not good:
        return
    for field in ("athena_s","chat_s","sql_s","checked_s"):
        values = sorted(r[field] for r in good)
        print(field,"first",good[0][field],"p50, p95",*[values[math.ceil(p*len(values))-1] for p in (0.50,0.95)])


if __name__ == "__main__":
    if sys.argv[1] == "report":
        report()
    elif sys.argv[1] == "check":
        verify_workgroup()
        print("Athena",direct(),"Context SQL",sql())
    else:
        run(int(sys.argv[1]))
