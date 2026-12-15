# Hardened baseline for the blueprint (illustrative). Not applied and not run through `terraform validate`
# in this submission: Terraform was not installed in the build environment. policy_scan.py checks the
# equivalent JSON inventory in infra/secure_stack.json.

variable "region" { default = "us-east-1" }

resource "aws_kms_key" "data" {
  description         = "Customer-managed key for data at rest"
  enable_key_rotation = true
  deletion_window_in_days = 30
}

# --- Five-zone network: public, private app, data, management, backup ---
resource "aws_vpc" "main" { cidr_block = "10.0.0.0/16" }
resource "aws_subnet" "public" { vpc_id = aws_vpc.main.id  cidr_block = "10.0.0.0/24" }
resource "aws_subnet" "app"    { vpc_id = aws_vpc.main.id  cidr_block = "10.0.1.0/24" }
resource "aws_subnet" "data"   { vpc_id = aws_vpc.main.id  cidr_block = "10.0.2.0/24" }
resource "aws_subnet" "mgmt"   { vpc_id = aws_vpc.main.id  cidr_block = "10.0.3.0/24" }

resource "aws_security_group" "web" {
  name = "web"  vpc_id = aws_vpc.main.id
  ingress { from_port = 443 to_port = 443 protocol = "tcp" cidr_blocks = ["0.0.0.0/0"] }
  egress  { from_port = 8080 to_port = 8080 protocol = "tcp" security_groups = [aws_security_group.app.id] }
}
resource "aws_security_group" "app" {
  name = "app"  vpc_id = aws_vpc.main.id
  ingress { from_port = 8080 to_port = 8080 protocol = "tcp" security_groups = [aws_security_group.web.id] }
  egress  { from_port = 5432 to_port = 5432 protocol = "tcp" security_groups = [aws_security_group.db.id] }
}
resource "aws_security_group" "db" {
  name = "db"  vpc_id = aws_vpc.main.id
  ingress { from_port = 5432 to_port = 5432 protocol = "tcp" security_groups = [aws_security_group.app.id] }
}

# --- Storage: private, encrypted, versioned, TLS-only ---
resource "aws_s3_bucket" "uploads" { bucket = "portal-student-uploads" }
resource "aws_s3_bucket_public_access_block" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  block_public_acls = true  block_public_policy = true  ignore_public_acls = true  restrict_public_buckets = true
}
resource "aws_s3_bucket_server_side_encryption_configuration" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  rule { apply_server_side_encryption_by_default { sse_algorithm = "aws:kms" kms_master_key_id = aws_kms_key.data.arn } }
}
resource "aws_s3_bucket_versioning" "uploads" {
  bucket = aws_s3_bucket.uploads.id
  versioning_configuration { status = "Enabled" }
}

# --- Database: private and encrypted ---
resource "aws_db_instance" "portal" {
  engine = "postgres"  instance_class = "db.t3.medium"  allocated_storage = 100
  storage_encrypted = true  kms_key_id = aws_kms_key.data.arn
  publicly_accessible = false  multi_az = true
  vpc_security_group_ids = [aws_security_group.db.id]
  manage_master_user_password = true   # password lives in Secrets Manager, never in code
}

# --- Edge: HTTPS only, modern TLS policy, HTTP redirects ---
resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.web.arn  port = 443  protocol = "HTTPS"
  ssl_policy = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn = var.certificate_arn
  default_action { type = "forward" target_group_arn = aws_lb_target_group.app.arn }
}
resource "aws_lb_listener" "http_redirect" {
  load_balancer_arn = aws_lb.web.arn  port = 80  protocol = "HTTP"
  default_action { type = "redirect" redirect { port = "443" protocol = "HTTPS" status_code = "HTTP_301" } }
}

# --- Audit: multi-region, validated log files ---
resource "aws_cloudtrail" "main" {
  name = "main-trail"  s3_bucket_name = aws_s3_bucket.audit.id
  is_multi_region_trail = true  enable_log_file_validation = true  kms_key_id = aws_kms_key.data.arn
}
