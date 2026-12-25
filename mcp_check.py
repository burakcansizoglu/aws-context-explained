"""One signed search and one expected SQL denial, no conversational prompts."""
import json
import urllib.request
from urllib.error import HTTPError
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from lab import account, data, name, REGION, sts, catalog

endpoint = f"https://context-mcp.{REGION}.api.aws/mcp"
policy = {"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"context:SearchAgentContext","Resource":data["arn"]}]}
auth = sts.assume_role(RoleArn=data["sales"],RoleSessionName="search-only",DurationSeconds=900,
                       Policy=json.dumps(policy))["Credentials"]
cred = Credentials(auth["AccessKeyId"],auth["SecretAccessKey"],auth["SessionToken"])
headers = {"Accept":"application/json, text/event-stream","Content-Type":"application/json"}


def call(method, params, n=None):
    msg = {"jsonrpc":"2.0","method":method,"params":params}
    if n is not None:
        msg["id"] = n
    body = json.dumps(msg).encode()
    req = AWSRequest(method="POST",url=endpoint,data=body,headers=headers)
    SigV4Auth(cred,"context-mcp",REGION).add_auth(req)
    request = urllib.request.Request(endpoint,data=body,headers=dict(req.headers.items()),method="POST")
    try:
        with urllib.request.urlopen(request,timeout=60) as response:
            if "Mcp-Session-Id" in response.headers:
                headers["Mcp-Session-Id"] = response.headers["Mcp-Session-Id"]
            raw = response.read().decode()
    except HTTPError as exc:
        print("HTTP",exc.code)
        raise
    if not raw:
        return {}
    if raw.startswith(("event:","data:")):
        raw = next(x[5:].strip() for x in raw.splitlines() if x.startswith("data:"))
    reply = json.loads(raw)
    if "error" in reply:
        print("RPC error",reply["error"]["code"])
        return {"isError":True,"message":reply["error"]["message"]}
    return reply["result"]


if __name__ == "__main__":
    hello = call("initialize",{"protocolVersion":"2025-06-18","capabilities":{},
                              "clientInfo":{"name":"context-sales-test","version":"1"}},1)
    headers["MCP-Protocol-Version"] = hello["protocolVersion"]
    print("MCP protocol",hello["protocolVersion"])
    call("notifications/initialized",{})
    tools = {}
    page = {}
    for i in range(10):
        reply = call("tools/list",page,i+2)
        tools.update({t["name"]:t for t in reply["tools"]})
        if not reply.get("nextCursor"):
            break
        page = {"cursor":reply["nextCursor"]}
    search = "context___SearchAgentContext"
    sql = "context___ExecuteSql"
    print("Search and SQL exposed",search in tools,sql in tools)
    if search not in tools:
        print("Available names",list(tools))
        raise RuntimeError("Inspect server tool names")
    response = call("tools/call",{"name":search,"arguments":{
        "agentContextId":data["ac"],"query":"refunds","searchType":"AUTO"}},20)
    print("Search error",response.get("isError",False),"refunds in response","refunds" in str(response).lower())
    if response.get("isError"):
        print(str(response).replace(account,"ID")[:300])
    if sql in tools:
        table = catalog.removesuffix("catalog")+f"table/{name}/orders"
        result = call("tools/call",{"name":sql,"arguments":{"agentContextId":data["ac"],"connectionId":data["conn"],
            "query":{"sql":{"statement":f'SELECT SUM("paid_eur") FROM "{table}"',"tables":[{"glueTableArn":table}]}}}},21)
        print("SQL error",result.get("isError"),str(result).replace(account,"ID").replace(name,"LAB")[:450])
        if not result.get("isError") or '403' not in str(result) or 'context:ExecuteSql' not in str(result):
            raise RuntimeError("Expected a specific ExecuteSql denial")
