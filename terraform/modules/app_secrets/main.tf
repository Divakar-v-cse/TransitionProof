# Application runtime secrets: the two values the API needs before it can serve a request and
# that must never sit in a task definition as plain text.
#
# WHY ONE SECRET WITH TWO KEYS
# ----------------------------
# ECS can inject individual JSON keys of a Secrets Manager secret as environment variables
# (`valueFrom = "<arn>:KEY::"`). One secret holding DATABASE_URL and SECRET_KEY means one
# resource to encrypt, one ARN to grant, and one place a rotation touches. The values are
# generated or composed by Terraform from the database module - nobody types them, and they
# appear in state only because Terraform created them (state must therefore stay remote and
# access-controlled; see backend.tf.example).
#
# WHY THE SECRET KEY IS ALPHANUMERIC
# ----------------------------------
# random_password's default alphabet contains characters that mean something in a JSON
# string, a shell, or a URL. The JWT signing key only needs entropy: 64 characters of
# [A-Za-z0-9] is about 380 bits, far beyond HS256's requirement, and it survives every
# transport unchanged. (The database password is different: it is used inside a URL and is
# percent-encoded by the database module.)
#
# WHY THE SECRET IS ENCRYPTED WITH THE PROJECT KEY
# ------------------------------------------------
# The account's default `aws/secretsmanager` key would do, but the project already owns a
# customer-managed, rotating KMS key used for S3 and RDS. Encrypting this secret with the
# same key keeps one key to audit and one key to revoke; the task execution role is granted
# kms:Decrypt on exactly this key (modules/compute).

variable "name" { type = string }

variable "kms_key_arn" { type = string }

variable "database_url" {
  description = "SQLAlchemy URL composed by the database module. Stored, never printed."
  type        = string
  sensitive   = true
}

resource "random_password" "secret_key" {
  length  = 64
  special = false
}

resource "aws_secretsmanager_secret" "app" {
  name        = "${var.name}-app"
  description = "Runtime secrets for ${var.name}: DATABASE_URL and SECRET_KEY. Generated, never typed."
  kms_key_id  = var.kms_key_arn
}

resource "aws_secretsmanager_secret_version" "app" {
  secret_id = aws_secretsmanager_secret.app.id
  secret_string = jsonencode({
    DATABASE_URL = var.database_url
    SECRET_KEY   = random_password.secret_key.result
  })
}

output "secret_arn" { value = aws_secretsmanager_secret.app.arn }
output "secret_name" { value = aws_secretsmanager_secret.app.name }
