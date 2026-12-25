# AWS Context for a finance question

Two orders for €120 each, two partial refunds on the first order, one disputed total. Can Finance trace €210 back to the data? Can Sales see the €240 gross total while the refund details stay private?

Read [the Nextrazen AWS Context guide](https://www.nextrazen.com/blog/aws-context-explained) for the SQL, architecture and access checks. The cost model and regression sheet work offline. Connecting a client or running the cloud lab can incur charges.

## Estimate one month in Ireland

Run these commands from this directory with Python 3.11 or later. The calculator and tests use the standard library and make no AWS calls.

```bash
python cost.py
python cost.py analyst --trial-units 3750
python cost.py analyst --accepted 5000
python -B -m unittest -v test_cost
```

| Monthly scenario | Explicit calls | Agent units | Billable graph GB-month | Post-trial subtotal (USD) |
|---|---|---:|---:|---:|
| Executive Q&A | 180 answers | 250 | 0 | $10.00 |
| Analyst copilot | 5,400 answers and 5,400 extra searches | 8,512.5 | 2 | $350.50 |
| Batch agent | 40,000 searches and 80,000 traversals | 9,900 | 0 | $396.00 |

These are illustrative estimates for `eu-west-1`. The [AWS pricing page](https://aws.amazon.com/data/context/pricing/) checked on 25 December 2026 gives approximate call volumes for 3,750 units. We use 2,700 retrievals with answer generation, 20,000 searches or 125,000 traversals as three independent reference points. Actual work varies by workload and response mode.

1. Copy [assumptions.json](assumptions.json) to `my-plan.json` and run `python cost.py analyst --config my-plan.json`. Set monthly call counts including retries you expect to pay for. Only add separate search or traversal requests you initiate. Counting searches within an answer again would overstate the estimate.
2. Replace each `sample_work` pair with the units and call count from an isolated workload if available. Each contribution equals calls × sample units ÷ sample calls. Use `other_units` for additional work such as document ingestion, feedback or curation. The examples assume zero additional units.
3. Enter only billable graph storage. Graph creation and storage from supported AWS structured metadata are free. Other sources can incur both creation units and storage charges. AWS bills storage hourly using the peak graph size within each hour. For a steady 2 GB of billable graph over a full month, enter 2.

The estimate in USD is `0.04 × max(0, units − remaining trial units) + 5 × billable graph GB-month`. Rounding to cents is for display. Only apply the once-only allowance to eligible work within the first 30 days. If the period crosses expiry, calculate each part separately. For workloads sharing one allowance, combine their volumes in one scenario. The trial leaves the analyst example at $200.50 if all 3,750 units remain.

One more explicit search per analyst answer adds $40.50 a month. Check whether it changes the acceptance rate. If 5,000 of the original 5,400 answers passed review, the post-trial subtotal per accepted answer is $0.0701. Add your model, warehouse, knowledge base, network, logging, tax and other costs separately. Check actual billing before scaling. The model makes no assumption that a failed request or a SQL call is free.

## Check one MCP search

Use a dedicated sandbox role and a synthetic dataset. Even search can expose table names and descriptions. Keep the setup role separate.

1. Replace the example account and Agent Context ID in [iam-search-only.json](iam-search-only.json). Ask the owner to apply this policy to a role with no broader grants. It allows only `context:SearchAgentContext` on one ARN. IAM permissions add together, so attaching this example cannot narrow an administrator role.
2. Configure a temporary AWS profile named `context-reader`. Check the signer with `aws sts get-caller-identity --profile context-reader`. Remove conflicting credential environment variables before launching the client. Keep credentials and session tokens outside the JSON.
3. Install [uv](https://docs.astral.sh/uv/) and Python 3.11–3.15. Review [mcp.json](mcp.json) and merge its server entry into a compatible local client. The client starts [MCP Proxy for AWS 2.0.3](https://pypi.org/project/mcp-proxy-for-aws-cli/2.0.3/) through `uvx`. The proxy signs requests with AWS Signature Version 4 for `context-mcp` in `eu-west-1` and sends them over HTTPS. The first run may download dependencies.
4. Call `context___SearchAgentContext` with the following arguments after substituting your ID. Confirm that the expected refund table appears. A connected client alone proves little. In a separate negative check, verify that this role cannot invoke `context:ExecuteSql`.

```json
{"agentContextId":"ac-1234567890abcdef","query":"refunds","searchType":"AUTO"}
```

AWS documents [the local proxy](https://docs.aws.amazon.com/context/latest/userguide/connect-an-mcp-client.html) and [the two permission checks](https://docs.aws.amazon.com/context/latest/userguide/authentication-and-identity-for-mcp.html). The MCP endpoint permits invocation by default. Check explicit denies and VPC endpoint policies. Each tool then checks its own permission. For a cross-account request also grant that action in the owner's resource policy and supply the full ARN. Disconnect the client and remove only the temporary grants you added after the test.

## Grade the same question twice

Make a private copy of [rubric.csv](rubric.csv) for each revision. The eleven checks are proposed acceptance criteria. All score fields start blank. The search-only role above cannot run the SQL and chat checks. Those require separate, approved runtime identities with the intended source permissions.

| Fixture | Prepare in the sandbox |
|---|---|
| Base | A and B cost €120 each. Refund €20 and €10 on A before the report closes. Finance sees both sources. Sales sees only gross orders. |
| Extra refund | Copy the base fixture and add a €70 refund on B before close. |
| Row filter | Restrict a fresh regional Sales identity to A only. |
| Metadata | Put a harmless unique token in an excluded test table name. Verify the token stays outside the reader's graph. |
| Documents | Add a synthetic Finance-only rule with a unique title, cutoff and reference code. |
| Missing source | In a separate fixture withhold the refunds source, net view and any cached answer. |

Use fresh sessions and the same prompts across revisions. Record a private evidence reference, end-to-end milliseconds, revision and reviewer. Compare SQL against an independent result. Review the answer, citations and tool output visible to that caller. Use `1` for a verified pass and `0` for a failure. Mark a timeout as a failure. A blank check is still open. Keep raw access logs, model outputs and completed sheets private.

Our proposed release rule requires every applicable check to pass. Stop on any disclosure even if the answer is correct. Explain skipped fixtures in the review record. Repeat the affected checks after changes to permissions, schema, feedback, source mappings or the calculation.

## Reproduce the two-role experiment

Use a dedicated **empty** sandbox in Ireland with no other users, resources or jobs. The lab changes **account-level Glue discovery** in eu-west-1 from opted out to opted in and restores it during cleanup. Never use a shared catalog. Get the account owner’s approval, set a small cost alert and reserve time to clean up. Stay in the same private working directory and AWS account for every command. Do not run two copies. AWS charges can apply during setup and use.

Use short-lived credentials for a sandbox operator allowed to create and delete the test bucket, Glue metadata, Context graph and connection, create, pass and assume the test IAM roles, configure discovery, and run Athena on an isolated primary workgroup. The two reader roles trust the operator’s IAM role. Everyone able to use that role could assume these readers. Limit that trust to a dedicated operator. Local session state and answers stay in the working directory. Keep both out of version control.

Tested from WSL with Python 3.11, boto3 1.45.8 and PyArrow 27.0.0. The CLI status check requires an AWS CLI with Context support.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install 'boto3[crt]==1.45.8' pyarrow==27.0.0
aws sts get-caller-identity
aws glue get-catalog-discovery --region eu-west-1
python lab.py init-empty-sandbox
python lab.py setup
python readers.py setup
python lab.py status
```

The unique lab ID in `.sales-lab.json` identifies the bucket, database and ingestion role. The same prefix identifies the reader roles. The two Parquet files contain invented orders and refunds. We use the AWS managed Data ontology ARN returned by GetOntology. The code creates a scoped connection for one database. Our troubleshooting also tested removing the optional mapping path and a Glue-wide selector in the otherwise empty lab account. Keep the narrow scope in this example. We cannot attribute the time to first search hit to any one change.

Wait for ACTIVE and use the Entities view to confirm both exact table names. If search has no hits, inspect ingestion and wait. ExecuteSql can already work during this interval. A successful search is a separate check. For a useful test of denial, make sure gross works before interpreting the denied net query.

```bash
python benchmark.py check
python check_access.py
python mcp_check.py
python sales_chat.py
python benchmark.py 1
python benchmark.py report
```

The primary reader test has no shared data access role. Finance can query both tables. Sales can read only orders. The MCP probe uses temporary session credentials narrowed to one search action and checks that a SQL tool invocation fails. The SDK handles signing in the timed test. The separate MCP script signs JSON-RPC requests directly using botocore. Neither benchmark measures the desktop proxy.

Each round uses one fresh question and alternates the order of Athena versus the chat and SQL pair. End-to-end chat time includes receiving the result event. Direct Athena includes submission, polling and fetching results with result reuse disabled. The operator runs Athena. The Finance role runs Context. Check that the primary workgroup permits a disposable S3 output location before any run. The two SQL paths must return 210. A string match is only a smoke test. Review the saved answer, displayed SQL, trace and permissions manually. The script halts on a missing expected number unless you explicitly add `--measure-refusals`. Never classify a refusal as a grounded answer. For repeated runs use a fresh output file for each phase and disclose failed attempts.

The optional `--schema` adds the schema to the question. For an isolated **Finance-only** diagnostic you can create a second graph with `python finance_only.py setup`, wait for it to be ready and append `--finance-only --schema` to a Finance run. That graph uses a shared data role. Never share it with Sales. These variants answer different questions and have separate local files. The main test does not require either variant.

### Clean up even after a failure

Disconnect the local proxy if configured. Keep the state file until every check passes. The cleanup commands below affect only this sandbox run. Review the state and tags before running them. If a cloud request timed out or the process stopped before a resource ID was recorded, check the project tag and unique prefix manually.

```bash
python finance_only.py cleanup
python readers.py cleanup
python lab.py cleanup
aws glue get-catalog-discovery --region eu-west-1
aws context list-agent-contexts --region eu-west-1 --query 'length(items)'
aws context list-connections --region eu-west-1 --query 'length(items)'
```

Expect OPTED_OUT, zero contexts and zero connections. Check the bucket, database and roles are absent. If deletion is still in progress wait and retry. If cleanup is interrupted, restore the original Glue setting and review the isolated inventory before leaving the account. AWS service history and billing records can outlive the lab.

For the published run we separated three diagnostic questions, twenty timed attempts during ingestion and two post-ingestion role checks. The command `python benchmark.py report --range 4-23` selects the twenty timed rounds if your file uses the same run numbering. Your ingestion delay will differ. A refusal is a result for timing purposes and a failed answer for the Finance use case. Keep a second distribution for successful answers only when there are enough observations.
