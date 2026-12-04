terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.region
}

locals {
  services = {
    gateway           = { port = 8000, cpu = 512, memory = 1024 }
    data-service      = { port = 8001, cpu = 256, memory = 512 }
    knowledge-service = { port = 8002, cpu = 512, memory = 2048 }
    voice-service     = { port = 8003, cpu = 256, memory = 512 }
    agent-service     = { port = 8004, cpu = 512, memory = 1024 }
    vision-service    = { port = 8005, cpu = 256, memory = 1024 }
  }
}

resource "aws_vpc" "kisanvaani" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "${var.project_name}-vpc" }
}

resource "aws_subnet" "public" {
  count                   = 2
  vpc_id                  = aws_vpc.kisanvaani.id
  cidr_block              = cidrsubnet(var.vpc_cidr, 8, count.index + 1)
  availability_zone       = data.aws_availability_zones.available.names[count.index]
  map_public_ip_on_launch = true
  tags                    = { Name = "${var.project_name}-public-${count.index}" }
}

data "aws_availability_zones" "available" {
  state = "available"
}

resource "aws_internet_gateway" "igw" {
  vpc_id = aws_vpc.kisanvaani.id
}

resource "aws_ecs_cluster" "main" {
  name = "${var.project_name}-${var.environment}"
}

resource "aws_ecr_repository" "services" {
  for_each = local.services
  name     = "${var.project_name}-${each.key}"
}

resource "aws_s3_bucket" "knowledge_artifacts" {
  bucket = "${var.project_name}-${var.environment}-knowledge-pack"
}

resource "aws_db_instance" "postgres" {
  identifier             = "${var.project_name}-${var.environment}-db"
  engine                 = "postgres"
  engine_version         = "16.3"
  instance_class         = var.db_instance_class
  allocated_storage      = 20
  db_name                = "kisanvaani"
  username               = "kisanvaani"
  password               = var.db_password
  skip_final_snapshot    = true
  publicly_accessible    = false
}

resource "aws_secretsmanager_secret" "sarvam_api_key" {
  name = "${var.project_name}/${var.environment}/sarvam-api-key"
}

resource "aws_ecs_task_definition" "service" {
  for_each                 = local.services
  family                   = "${var.project_name}-${each.key}"
  network_mode             = "awsvpc"
  requires_compatibilities = ["FARGATE"]
  cpu                      = each.value.cpu
  memory                   = each.value.memory

  container_definitions = jsonencode([
    {
      name      = each.key
      image     = "${aws_ecr_repository.services[each.key].repository_url}:latest"
      essential = true
      portMappings = [
        { containerPort = each.value.port, hostPort = each.value.port }
      ]
      environment = [
        { name = "FIXED_NOW", value = "2026-12-01T21:30:00+05:30" },
        { name = "SARVAM_LLM_MODEL", value = "sarvam-105b-conversations" }
      ]
    }
  ])
}
