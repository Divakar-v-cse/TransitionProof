# Infrastructure as Code (Phase 15)

Nothing in this folder is applied in Phase 1. It documents the intended AWS
topology so the application is designed for it from the start.

## Planned modules

```
terraform/
|-- environments/
|   |-- dev/          terraform.tfvars (never secrets)
|   `-- prod/
|-- modules/
|   |-- network/      VPC, public + private subnets, IGW, NAT, security groups
|   |-- compute/      EC2 instances, AMI lookup, user_data, IAM instance profile
|   |-- storage/      S3 evidence bucket: versioning, SSE-KMS, block public access
|   |-- iam/          least-privilege role + policy for S3 prefix access
|   |-- observability/CloudWatch log groups, alarms (5xx, CPU), dashboard
|   `-- database/     RDS PostgreSQL, private subnet group (optional in dev)
|-- backend.tf        remote state (S3 + DynamoDB lock)
`-- main.tf
```

## Non-negotiable rules

1. **No apply without explicit permission.** `terraform plan` only, until you say yes.
2. **No secrets in `.tf` or `.tfvars`.** Secrets come from environment variables
   or SSM Parameter Store.
3. S3 bucket: block public access, versioning on, encryption at rest, TLS-only
   bucket policy.
4. EC2 gets an IAM *instance role*, never long-lived access keys.
5. Security groups: 443 from the ALB only; SSH restricted to a stated CIDR, or
   replaced entirely by SSM Session Manager.
6. State is remote and locked; local state files are git-ignored.
