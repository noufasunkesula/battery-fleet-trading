#!/usr/bin/env bash
# Confirms nothing tagged project=p2-battery-fleet (or named p2-vpp-*) is left running.
set -uo pipefail
P=${AWS_PROFILE:-p1}; R=${AWS_REGION:-ap-south-1}; EXPECT=986724427840
ACCT=$(aws sts get-caller-identity --profile "$P" --query Account --output text)
[ "$ACCT" = "$EXPECT" ] || { echo "wrong account $ACCT"; exit 2; }
left=0
chk() { local n="$1"; shift; local out; out=$("$@" --profile "$P" --region "$R" --output text 2>/dev/null | grep -v '^None$' | grep -v '^$'); if [ -n "$out" ]; then echo "LEFT  $n: $out"; left=1; else echo "clean $n"; fi; }
chk lambda       aws lambda list-functions --query "Functions[?starts_with(FunctionName,'p2-vpp')].FunctionName"
chk stepfn       aws stepfunctions list-state-machines --query "stateMachines[?starts_with(name,'p2-vpp')].name"
chk schedules    aws scheduler list-schedules --query "Schedules[?starts_with(Name,'p2-vpp')].Name"
chk dynamodb     aws dynamodb list-tables --query "TableNames[?starts_with(@,'p2-vpp')]"
chk s3           aws s3api list-buckets --query "Buckets[?starts_with(Name,'p2-vpp')].Name"
chk ecr          aws ecr describe-repositories --query "repositories[?starts_with(repositoryName,'p2-vpp')].repositoryName"
chk iot-rules    aws iot list-topic-rules --query "rules[?starts_with(ruleName,'p2_vpp')].ruleName"
chk guardrails   aws bedrock list-guardrails --query "guardrails[?starts_with(name,'p2-vpp')].name"
chk iam-roles    aws iam list-roles --query "Roles[?starts_with(RoleName,'p2-vpp')].RoleName"
chk log-groups   aws logs describe-log-groups --query "logGroups[?contains(logGroupName,'p2-vpp') || starts_with(logGroupName,'/vpp')].logGroupName"
chk alarms       aws cloudwatch describe-alarms --query "MetricAlarms[?starts_with(AlarmName,'p2-vpp')].AlarmName"
chk dashboards   aws cloudwatch list-dashboards --query "DashboardEntries[?starts_with(DashboardName,'p2-vpp')].DashboardName"
chk kms-live     aws resourcegroupstaggingapi get-resources --tag-filters Key=project,Values=p2-battery-fleet --resource-type-filters kms --query "ResourceTagMappingList[].ResourceARN"
echo; [ $left = 0 ] && echo "TEARDOWN VERIFIED: nothing left" || { echo "RESOURCES REMAIN"; exit 1; }
