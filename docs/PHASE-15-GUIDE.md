# Phase 15 — Terraform and AWS Preparation

**Status:** complete as *preparation*. **No AWS resource has ever been created by this
repository.** **Kannada summary in each section.**

---

## 1. What this phase is, and what it is not

This phase writes the Terraform that *would* deploy TransitionProof, and validates it
locally. It deliberately stops one command short of reality.

| Done | Not done |
|---|---|
| Modules, variables, outputs for the whole stack | `terraform apply` |
| `fmt -check`, `validate`, `plan` (offline) | Any AWS account contacted for writes |
| Security posture: private database, default-deny ingress, least-privilege task role | DNS, certificates, a real domain |
| Cost reasoning by category | A cost estimate in rupees or dollars |

**Kannada.** ಇಲ್ಲಿ Terraform ಬರೆದು ಪರಿಶೀಲಿಸಿದ್ದೇವೆ. ಆದರೆ `terraform apply` ಓಡಿಸಿಲ್ಲ -
ಒಂದೂ AWS resource ಸೃಷ್ಟಿಯಾಗಿಲ್ಲ. ಇದು ಉದ್ದೇಶಪೂರ್ವಕ.

---

## 2. What a plan produces

```powershell
cd terraform
terraform fmt -check -recursive      # exit 0, clean
terraform validate                   # Success! The configuration is valid.
terraform plan -var-file plan.local.tfvars `
  -var 'availability_zones=["ap-south-1a","ap-south-1b"]' `
  -input=false -refresh=false -lock=false
```

```
Plan: 45 to add, 0 to change, 0 to destroy.
```

45 resources, grouped by module:

| Module | What it creates |
|---|---|
| `networking` | VPC, 2 public + 2 private subnets, IGW, 1 NAT gateway + EIP, route tables and associations |
| `security` | KMS key, ALB / ECS / RDS security groups, per-CIDR HTTPS ingress, ECS→RDS rule |
| `storage` | S3 evidence bucket: versioning, SSE-KMS, full public-access block, IAM policy for the task role |
| `database` | RDS PostgreSQL (private), subnet group, generated password in Secrets Manager |
| `compute` | ECR-less Fargate: cluster, task definition, service, ALB, listener, target group, two IAM roles |
| `monitoring` | CloudWatch log group and three alarms (5xx, unhealthy hosts, DB CPU) |
| root | `random_password`, `terraform_data` migration hint, outputs |

**Kannada.** 45 resource ಗಳು ಸೃಷ್ಟಿಯಾಗುವ ಯೋಜನೆ. ಆದರೆ ಇವು ಕೇವಲ ಯೋಜನೆ - ಯಾವುದೂ ನಿಜವಾಗಿ
ಸೃಷ್ಟಿಯಾಗಿಲ್ಲ.

---

## 3. The ingress decision (changed in this pass)

An earlier draft used `203.0.113.0/24` in a local variables file. That range is
**TEST-NET-3**, reserved by RFC 5737 for documentation: it routes nowhere. Using it as an
allow-list would look like "restricted" while actually meaning "nobody can connect", and it
teaches the wrong habit.

The current design removes the possibility of a placeholder hiding in the configuration:

```hcl
variable "allowed_ingress_cidrs" {
  description = "CIDRs allowed to reach the load balancer on 443. REQUIRED: there is
                 deliberately no default, because only you know your office or VPN range."
  type = list(string)
  # no default on purpose

  validation {
    condition     = !contains(var.allowed_ingress_cidrs, "0.0.0.0/0")
    error_message = "Do not expose the load balancer to the whole internet from this template."
  }
  validation {
    condition     = alltrue([for cidr in var.allowed_ingress_cidrs : can(cidrhost(cidr, 0))])
    error_message = "Every entry must be a valid IPv4 CIDR block."
  }
}
```

1. **Required.** A fresh clone cannot plan or apply until somebody states their network.
2. **Empty list = deny everyone.** Ingress is created as one standalone rule *per CIDR*:

```hcl
resource "aws_security_group_rule" "alb_https" {
  count             = length(var.allowed_ingress_cidrs)
  type              = "ingress"
  from_port         = 443
  to_port           = 443
  protocol          = "tcp"
  cidr_blocks       = [var.allowed_ingress_cidrs[count.index]]
  security_group_id = aws_security_group.alb.id
}
```

An inline `ingress` block with an empty `cidr_blocks` is a provider error, which is exactly
why the previous version needed a placeholder. Standalone rules make "no approved networks"
a legal state — a real default-deny — instead of forcing a fake CIDR to keep Terraform happy.
`terraform show -json plan.out` confirms `alb_https` rule count = **0** with the empty list.

Only 443 exists. This load balancer terminates TLS, so there is no plain-HTTP ingress to
forget about.

**Kannada.** `203.0.113.0/24` ಎಂಬುದು ದಾಖಲೆಗೆ ಮೀಸಲಾದ ವಿಳಾಸ - ಅದಕ್ಕೆ ಯಾವುದೂ ಸಂಪರ್ಕಿಸಲಾಗದು.
ಈಗ ಆ variable ಗೆ default ಇಲ್ಲ; ನಿಮ್ಮ ನೆಟ್‌ವರ್ಕ್ ನೀವೇ ಹೇಳಬೇಕು. ಖಾಲಿ ಪಟ್ಟಿ ಎಂದರೆ "ಯಾರಿಗೂ
ಬಾಗಿಲು ಇಲ್ಲ" - ಅದೇ ಸುರಕ್ಷಿತ ಆರಂಭ.

---

## 4. AWS architecture

```
                    Internet
                       |
              [ ALB :443, ingress = your CIDRs only ]
                    /            \
        public subnet 1        public subnet 2      (2 AZs)
              |                     |
        [ NAT gateway ]  ---------- +
              |
        private subnet 1        private subnet 2
              |                     |
        [ ECS Fargate task ]  [ ECS Fargate task ]   desired_count = 2
              |                     |
              +-------> [ RDS PostgreSQL, private, encrypted ] <---+
                              |
        [ S3 evidence bucket: versioned, SSE-KMS, no public access ]
        [ Secrets Manager: DB credential, generated by random_password ]
        [ CloudWatch: log group + 3 alarms ]
```

| Property | Value | Why |
|---|---|---|
| VPC | `10.20.0.0/16` (variable) | room for 4 subnets without overlap |
| Public subnets | `cidrsubnet(vpc, 8, 0..1)` | ALB and NAT only |
| Private subnets | `cidrsubnet(vpc, 8, 10..11)` | tasks and database, no route to the internet except via NAT |
| NAT | **one** gateway | documented cost trade-off: no AZ-level NAT redundancy |
| RDS | `publicly_accessible = false`, `storage_encrypted = true`, `backup_retention_period = 7`, `multi_az = false` | private by construction; single-AZ is a cost decision, stated |
| Task IAM | one bucket, one secret, one KMS key | least privilege, not `AmazonS3FullAccess` |
| DB password | `random_password` → Secrets Manager | never a variable, never in tfvars, never in state as plaintext input |
| State | local, git-ignored; remote backend prepared but commented out | a shared backend needs an account that does not exist yet |

**Kannada.** Database ಖಾಸಗಿ, ಒಳಗಿನಿಂದ ಮಾತ್ರ ಸಂಪರ್ಕ. Task role ಗೆ ಒಂದೇ bucket, ಒಂದೇ secret.
Database password ಯಾರೂ ಟೈಪ್ ಮಾಡುವುದಿಲ್ಲ - Terraform ಸೃಷ್ಟಿಸುತ್ತದೆ.

---

## 5. Planning without credentials

A `plan` normally reads `data.aws_availability_zones` and validates credentials against STS,
which requires an AWS account. Two small changes make an offline plan possible *without*
weakening the real configuration:

1. **`availability_zones` variable (root, default `[]`).** Empty means "ask AWS" — the
   correct behaviour on apply day. Supplying it removes the only read a plan needs:

```hcl
data "aws_availability_zones" "available" {
  count = length(var.availability_zones) == 0 ? 1 : 0
  state = "available"
}
locals {
  azs = length(var.availability_zones) > 0 ? var.availability_zones : data.aws_availability_zones.available[0].names
}
```

2. **`plan_override.tf` (local, git-ignored).** Terraform merges `*_override.tf`, so this
   machine can set `skip_credentials_validation`, `skip_requesting_account_id` and
   `skip_metadata_api_check` without changing `providers.tf` for everyone else.

A plan with no credentials cannot read, create or change a single resource. The gate that
matters — `apply` — still demands real credentials.

**Kannada.** Credentials ಇಲ್ಲದೆ plan ಮಾಡಲು ಎರಡು ಸಣ್ಣ ಬದಲಾವಣೆ. ಇದು ನಿಜವಾದ deployment
config ಅನ್ನು ದುರ್ಬಲಗೊಳಿಸುವುದಿಲ್ಲ; `apply` ಗೆ ಇನ್ನೂ ನಿಜವಾದ credentials ಬೇಕು.

---

## 6. Commands, in order, and what each one protects you from

```powershell
terraform fmt -check -recursive   # formatting drift in a diff
terraform init -backend=false     # downloads providers without touching state
terraform validate                # type errors, unknown arguments, bad references
terraform plan -var-file plan.local.tfvars ...   # what would actually change
# terraform apply                 # NEVER RUN in this project
```

`terraform destroy` is likewise never run: it is the command that would delete data, and no
data exists to delete.

**Kannada.** ಈ ನಾಲ್ಕು ಆಜ್ಞೆಗಳು ಮಾತ್ರ. `apply` ಮತ್ತು `destroy` ಎಂದೂ ಓಡಿಸಿಲ್ಲ.

---

## 7. Cost, by category (not by number)

| Item | How it bills |
|---|---|
| NAT gateway | hourly + per GB processed — usually the largest fixed cost of an idle stack |
| Fargate | per vCPU-second and per GB-second of running tasks |
| RDS | hourly for the instance + storage + backups |
| ALB | hourly + LCU |
| S3, KMS, CloudWatch, Secrets Manager | per request / per GB / per secret |
| ECR / data transfer | per GB stored and transferred |

Numbers are deliberately absent: prices change and a figure copied into a README becomes a
lie within a year. Use the AWS pricing calculator with your own region before applying.

**Kannada.** ಬೆಲೆ ಸಂಖ್ಯೆ ಬರೆಯಲಿಲ್ಲ - ಬದಲಾಗುತ್ತದೆ. ನಿಮ್ಮ region ನಲ್ಲಿ calculator ಬಳಸಿ.

---

## 8. What is still missing before this could serve real traffic

| Gap | Consequence |
|---|---|
| No ACM certificate / HTTPS listener wiring | the ALB listens on 443 but has no certificate in this template |
| No Route 53 record | no hostname |
| Local state only | no locking, no shared state for a team |
| `container_image` points at a tag, not a digest | a moving target |
| No ECR repository or CI push | images are built, not published |
| Single NAT, single-AZ database | an AZ failure is an outage |
| No WAF, no Shield | the ALB is the only edge control |
| No alarm actions (`alarm_action_arn = ""`) | alarms fire into the dashboard, nobody is paged |
| No backup restore test | retention is configured, recovery is unproven |

Each row is a decision to stop, not an oversight.

**Kannada.** ಇನ್ನೂ ಬೇಕಾಗಿರುವುದು: certificate, domain, remote state, image digest, ECR,
WAF, alarm action, restore test. ಇವು ಮುಂದಿನ ಹಂತ - ಮುಚ್ಚಿಡಲಿಲ್ಲ.
