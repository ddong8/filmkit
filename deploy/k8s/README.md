# filmkit Studio 云原生生产部署指南（Docker / RKE2 Kubernetes）

## 1. 构建并推送镜像到私有 Harbor
```bash
docker build -t <harbor-registry>/filmkit/studio:v2.0 .
docker push <harbor-registry>/filmkit/studio:v2.0
```

## 2. 创建密钥 Secret（严禁明文写入 Git）
```bash
kubectl apply -f deploy/k8s/deployment.yaml --dry-run=client
kubectl create namespace filmkit --dry-run=client -o yaml | kubectl apply -f -
kubectl create secret generic filmkit-secrets -n filmkit \
  --from-literal=FILMKIT_WEB_PASSWORD='<web-login-password>' \
  --from-literal=GEMINI_API_KEY='<gemini-api-key>'
```

## 3. 应用零停机更新清单
1) 将 `deploy/k8s/deployment.yaml` 中的 `image` 替换为私有镜像仓库地址。
2) 将 `deploy/k8s/service-ingress.yaml` 中的 `film.example.com` 替换为实际生产域名及 TLS Secret 名称。
3) 部署并观察滚动发布状态：
```bash
kubectl apply -f deploy/k8s/deployment.yaml
kubectl apply -f deploy/k8s/service-ingress.yaml
kubectl rollout status deployment/filmkit-studio -n filmkit
```

## 4. 存储与性能建议
- PVC `filmkit-data` 挂载于 `/data/filmkit`，持久化 SQLite 数据库（`studio.db`、`tasks.db`）、素材库（`assets/`）与成片（`films/`）。
- 若需水平多副本扩展，请将 PVC 切换为 RWX 存储类（如 NFS / CephFS）并将任务队列与 Studio 数据库迁移至 PostgreSQL + Redis。
