variable "name" { type = string }
variable "private_subnet_ids" { type = list(string) }
variable "security_group_id" { type = string }
variable "instance_class" { type = string }
variable "db_name" { type = string }
variable "db_username" { type = string }
variable "kms_key_arn" { type = string }

resource "random_password" "db" {
  length           = 32
  special          = true
  override_special = "!#%*()-_=+[]{}:?"
}

resource "aws_db_subnet_group" "this" {
  name       = "${var.name}-db"
  subnet_ids = var.private_subnet_ids
  tags       = { Name = "${var.name}-db-subnets" }
}

resource "aws_db_instance" "this" {
  identifier                 = "${var.name}-db"
  engine                     = "postgres"
  engine_version             = "16"
  instance_class             = var.instance_class
  allocated_storage          = 20
  max_allocated_storage      = 100
  storage_type               = "gp3"
  storage_encrypted          = true
  kms_key_id                 = var.kms_key_arn
  db_name                    = var.db_name
  username                   = var.db_username
  password                   = random_password.db.result
  db_subnet_group_name       = aws_db_subnet_group.this.name
  vpc_security_group_ids     = [var.security_group_id]
  publicly_accessible        = false
  multi_az                   = false
  backup_retention_period    = 7
  deletion_protection        = true
  skip_final_snapshot        = false
  final_snapshot_identifier  = "${var.name}-db-final"
  auto_minor_version_upgrade = true

  tags = { Name = "${var.name}-db" }
}

resource "aws_secretsmanager_secret" "db" {
  name        = "${var.name}-db-credentials"
  description = "RDS master credentials for ${var.name}. Generated, never typed."
  kms_key_id  = var.kms_key_arn
}

resource "aws_secretsmanager_secret_version" "db" {
  secret_id = aws_secretsmanager_secret.db.id
  secret_string = jsonencode({
    username = var.db_username
    password = random_password.db.result
    host     = aws_db_instance.this.address
    port     = aws_db_instance.this.port
    dbname   = var.db_name
  })
}

output "endpoint" { value = aws_db_instance.this.address }
output "secret_arn" { value = aws_secretsmanager_secret.db.arn }
output "instance_id" { value = aws_db_instance.this.identifier }

# The URL SQLAlchemy is actually given (DATABASE_URL). The application reads one URL, not
# five separate parts, so the parts are assembled here - next to the password and the
# endpoint that they describe - and handed to the app-secrets module as one sensitive value.
#
# Every component goes through urlencode(): the generated password deliberately contains
# characters such as # % + ? = that terminate a URL's userinfo or query string if left raw.
# urlencode() is the query-string encoder (a space becomes "+"), which is safe here because
# the generator's alphabet has no spaces; raw "+" in the password becomes %2B.
#
# sslmode=require makes the driver refuse a plaintext connection. RDS always serves TLS, and
# "require" encrypts without pinning the RDS CA (verify-full would need the RDS CA bundle
# mounted in the image); it is still strictly better than the libpq default of "prefer".
output "database_url" {
  description = "SQLAlchemy URL for the RDS instance, with sslmode=require."
  # No literal credential is on the value line: username, password, host, port and database
  # name are all interpolations (the password exists only in Terraform state and Secrets
  # Manager). The scanner matches the URL shape alone, so the opt-out sits on that line.
  value     = "postgresql+psycopg://${urlencode(var.db_username)}:${urlencode(random_password.db.result)}@${aws_db_instance.this.address}:${aws_db_instance.this.port}/${urlencode(var.db_name)}?sslmode=require" # secret-scan: ignore - HCL interpolations only, no literal credential
  sensitive = true
}
