# Kubernetes deployment

1. Replace the placeholder values in `base/secret-template.yaml` locally before
   applying the manifests. Do not commit real credentials.
2. Build the four service images from the repository root with the Dockerfiles
   under `services/`, using the corresponding `idea-validator/<service>:latest`
   tags.
3. Apply the resources with `kubectl apply -k k8s`.
4. The `ingestion-manual` Job is suspended by default. After Postgres and
   Qdrant are ready, start it with:

   ```powershell
   kubectl patch job ingestion-manual -n idea-validator --type merge -p '{"spec":{"suspend":false}}'
   ```

The CronJob runs the deterministic fixture ingestion daily. `kubectl kustomize
k8s` renders the complete resource set before applying it.
