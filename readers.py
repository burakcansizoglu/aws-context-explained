"""Two narrow sandbox identities. Never store their credentials."""
from lab import (ctx, data, name, glue, account, catalog, role_tags, iam, sts, caller, mark,
                 json, absent, cfg, REGION, step, boto3, sys, time)


def setup():
    if not data.get("ac") or data.get("closed"):
        raise ValueError("No active lab")
    principal = caller["Arn"]
    if ":assumed-role/" in principal:
        principal = iam.get_role(RoleName=principal.split("/")[1])["Role"]["Arn"]
    for reader in ["finance","sales"]:
        role = name + "-" + reader
        if not data.get(reader):
            trust = {"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"AWS":principal},
                     "Action":"sts:AssumeRole"}]}
            r = iam.create_role(RoleName=role, AssumeRolePolicyDocument=json.dumps(trust), Tags=role_tags)
            mark(**{reader:r["Role"]["Arn"]})
        bucket = f"arn:aws:s3:::{name}"
        base = catalog.removesuffix("catalog")
        tables = ["orders","refunds"] if reader=="finance" else ["orders"]
        def allow(actions, resources):
            return {"Effect":"Allow","Action":actions,"Resource":resources}
        statements = [
            allow(["context:SearchAgentContext","context:ExecuteSql","context:AgenticRetrieveStream",
                   "context:AgenticRetrieve","context:TraverseAgentContext"],data["arn"]),
            allow(["glue:GetTable","glue:GetPartitions","glue:GetDatabase"],
                  [catalog,base+"database/"+name]+[base+f"table/{name}/{t}" for t in tables]),
            allow(["s3:ListBucket","s3:GetBucketLocation"],bucket),
            allow("s3:GetObject",[bucket+"/"+t+"/*" for t in tables]),
            allow("lakeformation:GetDataAccess","*")]
        policy = {"Version":"2012-10-17","Statement":statements}
        iam.put_role_policy(RoleName=role, PolicyName="fixture", PolicyDocument=json.dumps(policy))
        step(reader+" configured")
    time.sleep(10)


def client(reader):
    auth = sts.assume_role(RoleArn=data[reader],RoleSessionName="sales-check",DurationSeconds=1800)["Credentials"]
    return boto3.client("context",region_name=REGION,config=cfg,aws_access_key_id=auth["AccessKeyId"],
                        aws_secret_access_key=auth["SecretAccessKey"],aws_session_token=auth["SessionToken"])


def cleanup():
    for reader in ["finance","sales"]:
        role = name + "-" + reader
        if data.get(reader) and not absent(iam.get_role,RoleName=role):
            if iam.get_role(RoleName=role)["Role"]["Arn"] != data[reader]:
                raise RuntimeError("Unexpected reader role")
            if not absent(iam.get_role_policy,RoleName=role,PolicyName="fixture"):
                iam.delete_role_policy(RoleName=role,PolicyName="fixture")
            iam.delete_role(RoleName=role)
        if not absent(iam.get_role,RoleName=role):
            raise RuntimeError("Reader cleanup incomplete")
        step(reader+" role absent")


if __name__ == "__main__":
    {"setup":setup,"cleanup":cleanup}[sys.argv[1]]()
