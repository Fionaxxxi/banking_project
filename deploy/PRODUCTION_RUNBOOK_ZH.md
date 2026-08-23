# 生产替换操作手册

## 已由代码完成

- JWT Bearer Token 校验、过期校验、issuer/audience 校验。
- 生产模式下拒绝使用客户端权限请求头。
- PostgreSQL Research Repository 适配器。
- Redis 队列、租约、心跳、取消信号适配器。
- PostgreSQL 初始化 SQL。
- Docker Compose、生产 Dockerfile 和配置检查脚本。

## 仍需由部署者完成

1. 从身份平台取得 OIDC issuer、audience 和签发配置。
2. 创建生产 JWT 密钥或确认身份平台的签名方案。
3. 创建 `agent/.env.production`，参考 `.env.production.example` 填入真实值。
4. 设置 `POSTGRES_PASSWORD` 和 `REDIS_PASSWORD`。
5. 确认数据库和 Redis 的网络、磁盘、备份和访问控制。
6. 执行 `deploy/production_check.ps1`。
7. 启动 PostgreSQL、Redis 和 Agent。
8. 用真实 JWT 调用 `/health`、Research API 和需要权限的接口。
9. 配置反向代理、TLS、域名、日志收集和告警。

## 启动命令

```powershell
$env:POSTGRES_PASSWORD = "真实数据库密码"
$env:REDIS_PASSWORD = "真实 Redis 密码"
docker compose -f deploy/docker-compose.production.yml up -d --build
```

如果使用外部 PostgreSQL/Redis，不启动 Compose 中对应服务，只需把连接串写入 `agent/.env.production`。

## 重要说明

当前 JWT 生产实现支持 HS256。若身份平台签发 RS256/OIDC Token，需要在部署前把 JWT 验证器切换为 JWKS 公钥验证，不能用 HS256 密钥验证 RS256 Token。
