"""One allowed query, a forbidden one and a catalog search, all as Sales."""
import benchmark as b
from readers import client
from lab import data, name, catalog, ClientError


def check():
    b.ctx = client("sales")
    hits = b.ctx.search_agent_context(agentContextId=data["ac"],query="refunds",searchType="AUTO")["items"]
    print("Sales search hits",len(hits),"contains refunds", "refunds" in str(hits).lower())
    arn = catalog.removesuffix("catalog")+f"table/{name}/orders"
    result = b.ctx.execute_sql(agentContextId=data["ac"],connectionId=data["conn"],
        query={"sql":{"statement":f'SELECT SUM("paid_eur") AS gross FROM "{arn}"',
                      "tables":[{"glueTableArn":arn}]}})
    print("Sales gross",result["rows"])
    try:
        b.sql()
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "AccessDeniedException":
            raise
        print("Sales net denied by ExecuteSql")
    else:
        raise RuntimeError("Unexpected access to refunds")


if __name__ == "__main__":
    check()
