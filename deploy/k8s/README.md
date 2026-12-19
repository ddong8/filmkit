# filmkit Studio 云原生生产部署指南（Docker / Kubernetes）

## 1. 构建并推送镜像到镜像仓库
```bash
docker build -t ghcr.io/ddong8/filmkit:v3.4.0 .
docker push ghcr.io/ddong8/filmkit:v3.4.0
```

## 2. 创建密钥 Secret（严禁明文写入 Git）
```bash
kubectl create namespace filmkit --dry-run=client -o yaml | kubectl apply -f -
kubectl create secret generic filmkit-secrets -n filmkit \
  --from-literal=FILMKIT_WEB_PASSWORD='<web-login-password>' \
  --from-literal=GEMINI_API_KEY='<gemini-api-key>'
```

## 3. 应用安全加固清单
1) 将 `deploy/k8s/deployment.yaml` 中的 `image` 锁定为发布版本号或短 SHA（禁止使用 `:latest`）。
2) 将 `deploy/k8s/service-ingress.yaml` 中的 `film.example.com` 替换为实际生产域名及 TLS Secret 名称。
3) 若通过网关接入企业 SSO，请在 Deployment 注入 `FILMKIT_TRUST_SSO_HEADER=1` 与受信反代网段 `FILMKIT_TRUSTED_PROXY_CIDRS`，并由网关注入 `x-filmkit-user`、`x-filmkit-role`、`x-filmkit-tenant`。
4) 部署并观察更新状态（采用 `Recreate` 策略避免 RWO PVC 挂载冲突与 SQLite 双写）：
```bash
kubectl apply -f deploy/k8s/deployment.yaml
kubectl apply -f deploy/k8s/service-ingress.yaml
kubectl rollout status deployment/filmkit-studio -n filmkit
```

## 4. 存储与扩展建议
- PVC `filmkit-data` 挂载于 `/data/filmkit`，持久化 SQLite 数据库（`studio.db`、`queue.db`）、素材库（`assets/`）与成片（`films/`）。
- 自 v3.4.0 起容器默认以非 root（`1000:1000`）运行。若从旧版（root 权限写入的历史 PVC）原地升级，请在 Deployment 中配置 `securityContext.fsGroup: 1000` 并一次性对卷内 `0600` 历史文件（如 `.filmkit_serve/colab-cli/keyring.json`）执行 `chown -R 1000:1000 /data/filmkit`。
- 若需水平多副本与滚动更新，请先将 PVC 切换为 RWX 存储类（如 NFS / CephFS），并将任务队列与 Studio 数据库迁移至 PostgreSQL + Redis。
