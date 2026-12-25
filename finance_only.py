"""Optional recovery exercise for a dedicated Finance audience only."""
from lab import (name, data, account, REGION, iam, role_tags, mark, time, catalog,
                 ctx, json, dbpath, absent, step, sys)


def provision():
    if not name or data.get("closed"):
        raise ValueError("Check state")
    role = name + "-data"
    if not data.get("data_role"):
        assume = {"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"context.amazonaws.com"},
                  "Action":"sts:AssumeRole","Condition":{"StringEquals":{"aws:SourceAccount":account},
                  "ArnLike":{"aws:SourceArn":f"arn:aws:context:{REGION}:{account}:*"}}}]}
        result = iam.create_role(RoleName=role, AssumeRolePolicyDocument=json.dumps(assume),Tags=role_tags)
        mark(data_role=result["Role"]["Arn"])
    permissions = iam.get_role_policy(RoleName=name+"-finance",PolicyName="fixture")["PolicyDocument"]
    permissions["Statement"] = [s for s in permissions["Statement"] if s["Resource"]!=data["arn"]]
    if any("context:" in str(s) for s in permissions["Statement"]):
        raise ValueError("Only allow source reads")
    iam.put_role_policy(RoleName=role,PolicyName="source",PolicyDocument=json.dumps(permissions))
    time.sleep(10)
    if not data.get("private_conn"):
        new = ctx.create_connection(name=role,clientToken=name+"-second",tags=tags,
              dataSource={"type":"GLUE_DATA_CATALOG","location":{"arn":catalog}},
              ingestionConfig={"roleArn":data["role"]},accessConfig={"iamRole":{"roleArn":data["data_role"]}},
              scope={"selectors":[{"path":[{"level":"glueCatalog","id":catalog},{"level":"glueService","id":"GLUE"}]+dbpath}]})
        mark(private_conn=new["id"])
    if not data.get("private_ac"):
        graph = ctx.create_agent_context(name=role,clientToken=name+"-secondgraph",tags=tags,
                connectionMappings=[{"connectionId":data["private_conn"],
                    "ontologyMappings":[{"ontologyId":ctx.get_ontology(ontologyId="data")["arn"]}]}])
        mark(private_ac=graph["id"],private_arn=graph["arn"])
    iam.put_role_policy(RoleName=name+"-finance",PolicyName="private",PolicyDocument=json.dumps({
        "Version":"2012-10-17","Statement":[{"Effect":"Allow","Resource":data["private_arn"],
         "Action":["context:AgenticRetrieve","context:AgenticRetrieveStream","context:ExecuteSql",
                   "context:SearchAgentContext","context:TraverseAgentContext"]}]}))
    step("Finance-only graph created. No grant to Sales.")


def destroy():
    if not name:
        raise ValueError("No state")
    role = name + "-data"
    if not absent(iam.get_role_policy,RoleName=name+"-finance",PolicyName="private"):
        iam.delete_role_policy(RoleName=name+"-finance",PolicyName="private")
    for key, getter, delete, arg in [("private_ac",ctx.get_agent_context,ctx.delete_agent_context,"agentContextId"),
                                     ("private_conn",ctx.get_connection,ctx.delete_connection,"connectionId")]:
        if not data.get(key):
            continue
        args = {arg:data[key]}
        if absent(getter, **args):
            continue
        obj = getter(**args)
        if obj["name"] != role:
            raise RuntimeError("Unexpected resource")
        if obj["status"] != "DELETING":
            delete(**args, **({"deletionMode":"RETAIN"} if key=="private_conn" else {}))
        for _ in range(90):
            if absent(getter, **args):
                break
            time.sleep(4)
        else:
            raise TimeoutError("Wait and retry cleanup")
    if data.get("data_role") and not absent(iam.get_role,RoleName=role):
        if not absent(iam.get_role_policy,RoleName=role,PolicyName="source"):
            iam.delete_role_policy(RoleName=role,PolicyName="source")
        iam.delete_role(RoleName=role)
    if not absent(iam.get_role,RoleName=role):
        raise RuntimeError("Recheck data role")
    step("Finance-only graph, connection and data role absent")


if __name__ == "__main__":
    {"setup":provision,"cleanup":destroy}[sys.argv[1]]()
