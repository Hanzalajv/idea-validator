pipeline {
    agent any

    stages {
        stage('Install dependencies') {
            steps {
                sh 'python3 -m pip install -r requirements-dev.txt'
            }
        }

        stage('Lint') {
            steps {
                sh 'ruff check .'
            }
        }

        stage('Type check') {
            steps {
                sh 'mypy services libs jobs'
            }
        }

        stage('Tests') {
            steps {
                sh 'pytest services jobs tests -v'
            }
        }

        stage('Kubernetes validation') {
            steps {
                sh 'pytest tests/test_k8s_and_ci_manifests.py -v'
                sh 'kubectl kustomize k8s > /tmp/idea-validator-manifests.yaml'
                sh 'kubeconform -strict -summary -skip Kustomization,VerticalPodAutoscaler /tmp/idea-validator-manifests.yaml'
            }
        }

        stage('Docker builds') {
            steps {
                sh '''
                    for service in verdict tools kb analyst; do
                        docker build -f services/$service/Dockerfile -t idea-validator/$service:ci .
                    done
                '''
            }
        }

        stage('Nightly evaluation') {
            steps {
                sh 'python3 -m jobs.evaluation.eval_harness --baseline eval/results/baseline.json --output eval/results/jenkins_eval.json'
                sh 'python3 -m jobs.evaluation.drift_report --source sample --output eval/results/jenkins_drift_report.json'
            }
        }
    }

    post {
        always {
            archiveArtifacts artifacts: 'eval/results/*.json,eval/results/*.md', allowEmptyArchive: true
        }
    }
}