"""Disposable, EMPTY sandbox only. See README before running."""
import json
import re
import secrets
import sys
import time
from pathlib import Path
import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

REGION = "eu-west-1"
session = boto3.Session(region_name=REGION)
cfg = Config(retries={"total_max_attempts": 1}, read_timeout=330)
ctx, glue, ath, iam, s3, sts = [session.client(n, config=cfg)
                              for n in ("context", "glue", "athena", "iam", "s3", "sts")]
caller = sts.get_caller_identity()
account = caller["Account"]
catalog = f"arn:aws:glue:{REGION}:{account}:catalog"
state = Path(".sales-lab.json")
data = json.loads(state.read_text()) if state.exists() else {}
if data and (data["account"] != account or not re.fullmatch("saleslab[a-f0-9]{12}", data["name"])):
    raise RuntimeError("Account or lab ID mismatch")
name = data.get("name")
tags = {"Project": "context-sales-lab", "Owner": "lab-operator", "Lab": name}
role_tags = [{"Key": k, "Value": v} for k, v in tags.items()]
dbpath = [{"level": "glueDatabase", "id": name}]
tables = ("orders", "refunds")
query = ('WITH r AS (SELECT "order_id", SUM("refund_eur") AS refunded FROM {refunds} GROUP BY "order_id") '
         'SELECT SUM(o."paid_eur" - COALESCE(r.refunded,0)) AS net_eur '
         'FROM {orders} o LEFT JOIN r ON o."order_id" = r."order_id"')


def mark(**kw):
    data.update(kw)
    tmp = state.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(state)


def step(msg):
    print(time.strftime("%H:%M:%S", time.gmtime()), msg, flush=True)


def create():
    if data or glue.get_databases()["DatabaseList"] or ctx.list_agent_contexts()["items"] or ctx.list_connections()["items"]:
        raise RuntimeError("Use an empty sandbox and a fresh working directory")
    if glue.get_catalog_discovery()["Mode"] != "OPTED_OUT":
        raise RuntimeError("This example requires discovery initially off")
    mark(name="saleslab" + secrets.token_hex(6), account=account, discovery_before="OPTED_OUT")
    step("New lab recorded. Run setup next.")


def setup():
    import pyarrow as pa
    import pyarrow.parquet as pq
    if not data or data.get("closed"):
        raise RuntimeError("Run init in a new directory first")
    if not data.get("bucket"):
        s3.create_bucket(Bucket=name, CreateBucketConfiguration={"LocationConstraint": REGION})
        mark(bucket=True)
        s3.put_public_access_block(Bucket=name, PublicAccessBlockConfiguration={
            k: True for k in ("BlockPublicAcls","IgnorePublicAcls","BlockPublicPolicy","RestrictPublicBuckets")})
        s3.put_bucket_tagging(Bucket=name, Tagging={"TagSet": role_tags})
    if not data.get("database"):
        glue.create_database(DatabaseInput={"Name": name}, Tags=tags)
        mark(database=True)
    for table, field, ids, amounts in (("orders","paid_eur",["A","B"],[120,120]),
                                       ("refunds","refund_eur",["A","A"],[20,10])):
        if data.get(table):
            continue
        buf = pa.BufferOutputStream()
        pq.write_table(pa.table({"order_id": ids, field: amounts}), buf)
        s3.put_object(Bucket=name, Key=f"{table}/fixture.parquet", Body=buf.getvalue().to_pybytes())
        desc = ("One paid order per order_id. Amount paid in whole euros before refunds."
                if table == "orders" else "One refund per row in whole euros. An order can have many refunds or none.")
        sd = {"Location": f"s3://{name}/{table}/","Columns":[{"Name":"order_id","Type":"string"},
              {"Name":field,"Type":"bigint"}],"InputFormat":"org.apache.hadoop.hive.ql.io.parquet.MapredParquetInputFormat",
              "OutputFormat":"org.apache.hadoop.hive.ql.io.parquet.MapredParquetOutputFormat",
              "SerdeInfo":{"SerializationLibrary":"org.apache.hadoop.hive.ql.io.parquet.serde.ParquetHiveSerDe"}}
        glue.create_table(DatabaseName=name, TableInput={"Name":table, "Description":desc, "TableType":"EXTERNAL_TABLE",
                          "StorageDescriptor":sd,"Parameters":{"classification":"parquet","EXTERNAL":"TRUE"},"PartitionKeys":[]})
        mark(**{table: True})
    if not data.get("role"):
        trust = {"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"glue.amazonaws.com"},
                 "Action":"sts:AssumeRole","Condition":{"StringEquals":{"aws:SourceAccount":account},
                 "ArnLike":{"aws:SourceArn":[catalog,catalog+"/*"]}}}]}
        role = iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(trust), Tags=role_tags)
        mark(role=role["Role"]["Arn"])
    if not data.get("policy"):
        policy = {"Version":"2012-10-17", "Statement":[{"Effect":"Allow","Action":"context:IngestAgentContext",
                 "Resource":"*", "Condition":{"ArnLike":{"context:SourceArn":[catalog,catalog+"/*"]},
                 "StringEquals":{"aws:ResourceAccount":account}}},
                 {"Effect":"Allow","Action":"glue:SendMetadata","Resource":catalog}]}
        iam.put_role_policy(RoleName=name,PolicyName="metadata",PolicyDocument=json.dumps(policy))
        mark(policy=True)
        time.sleep(10)
    if not data.get("discovery"):
        if [d["Name"] for d in glue.get_databases()["DatabaseList"]] != [name]:
            raise RuntimeError("Another database is present")
        mark(discovery=True)
        glue.put_catalog_discovery(Mode="OPTED_IN")
    step("Discovery " + glue.get_catalog_discovery()["Mode"])
    if not data.get("conn"):
        result = ctx.create_connection(name=name, clientToken=name+"-conn",
                 dataSource={"type":"GLUE_DATA_CATALOG","location":{"arn":catalog}},
                 ingestionConfig={"roleArn":data["role"]}, tags=tags,
                 scope={"selectors":[{"path":[{"level":"glueService","id":"GLUE"}]+dbpath}]})
        mark(conn=result["id"])
    step("Connection " + ctx.get_connection(connectionId=data["conn"])["status"])
    if not data.get("ac"):
        result = ctx.create_agent_context(name=name, clientToken=name+"-graph",tags=tags,
                 connectionMappings=[{"connectionId":data["conn"],"ontologyMappings":[{"ontologyId":ctx.get_ontology(ontologyId="data")["arn"]}],
                                     "pathSegments":dbpath}])
        mark(ac=result["id"],arn=result["arn"])
    status()


def status():
    graph = ctx.get_agent_context(agentContextId=data["ac"])
    step("Graph " + graph["status"])
    if graph["status"] == "ACTIVE":
        hits = ctx.search_agent_context(agentContextId=data["ac"],query="refunds",searchType="AUTO")
        step(f"Search returned {len(hits['items'])} items")


def absent(fn, **kw):
    try:
        fn(**kw)
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("ResourceNotFoundException","NoSuchEntity","EntityNotFoundException","404","NoSuchBucket"):
            return True
        raise
    return False


def cleanup():
    if not data or data.get("closed"):
        raise RuntimeError("No open lab in this directory")
    for role in (name+"-finance",name+"-sales",name+"-data"):
        if not absent(iam.get_role,RoleName=role):
            raise RuntimeError("Clean up finance_only.py and readers.py first")
    for key, getter, delete, arg in [("ac",ctx.get_agent_context,ctx.delete_agent_context,"agentContextId"),
                                     ("conn",ctx.get_connection,ctx.delete_connection,"connectionId")]:
        if not data.get(key):
            continue
        args = {arg:data[key]}
        if absent(getter, **args):
            continue
        obj = getter(**args)
        if obj["name"] != name:
            raise RuntimeError("Unexpected resource")
        if obj["status"] != "DELETING":
            delete(**args, **({"deletionMode":"RETAIN"} if key=="conn" else {}))
        for _ in range(90):
            if absent(getter, **args):
                break
            time.sleep(4)
        else:
            raise TimeoutError("Wait and retry cleanup")
        step(key+" removed")
    if data.get("discovery"):
        if any(d["Name"] != name for d in glue.get_databases()["DatabaseList"]):
            raise RuntimeError("New database found. Review the discovery setting with its owner.")
        glue.put_catalog_discovery(Mode=data["discovery_before"])
        if glue.get_catalog_discovery()["Mode"] != "OPTED_OUT":
            raise RuntimeError("Verify catalog discovery manually")
        step("Discovery restored to OPTED_OUT")
    if data.get("database") and not absent(glue.get_database,Name=name):
        if any(t["Name"] not in tables for t in glue.get_tables(DatabaseName=name)["TableList"]):
            raise RuntimeError("Unexpected tables in lab database")
        glue.delete_database(Name=name)
    if data.get("role") and not absent(iam.get_role,RoleName=name):
        if not absent(iam.get_role_policy,RoleName=name,PolicyName="metadata"):
            iam.delete_role_policy(RoleName=name,PolicyName="metadata")
        iam.delete_role(RoleName=name)
    if data.get("bucket") and not absent(s3.head_bucket,Bucket=name,ExpectedBucketOwner=account):
        if s3.get_bucket_versioning(Bucket=name).get("Status"):
            raise RuntimeError("Unexpected bucket versioning")
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=name):
            for obj in page.get("Contents",[]):
                if not obj["Key"].startswith(("orders/","refunds/","results/")):
                    raise RuntimeError("Unexpected object")
                s3.delete_object(Bucket=name,Key=obj["Key"],ExpectedBucketOwner=account)
        s3.delete_bucket(Bucket=name,ExpectedBucketOwner=account)
    if not all([absent(glue.get_database,Name=name),absent(iam.get_role,RoleName=name),
                absent(s3.head_bucket,Bucket=name,ExpectedBucketOwner=account),
                not ctx.list_agent_contexts()["items"],not ctx.list_connections()["items"]]):
        raise RuntimeError("Recheck inventory")
    mark(closed=True)
    step("No lab database, bucket, ingestion role, Agent Context or connection remaining")


if __name__ == "__main__":
    try:
        {"init-empty-sandbox":create,"setup":setup,"status":status,"cleanup":cleanup}[sys.argv[1]]()
    except ClientError as exc:
        print(exc.operation_name,exc.response["Error"]["Code"],re.sub(r"\d{12}","ACCOUNT",exc.response["Error"]["Message"])[:800])
        sys.exit(1)
