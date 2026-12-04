output "ecs_cluster_name" {
  value = aws_ecs_cluster.main.name
}

output "ecr_repositories" {
  value = { for k, v in aws_ecr_repository.services : k => v.repository_url }
}

output "knowledge_bucket" {
  value = aws_s3_bucket.knowledge_artifacts.bucket
}

output "postgres_endpoint" {
  value = aws_db_instance.postgres.endpoint
}
