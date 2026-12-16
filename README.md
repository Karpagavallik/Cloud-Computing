# Cloud Text Analysis Service (COMM034)

Serverless system on Google Cloud that analyses text files, caches results by content hash, loads metadata into a data warehouse and reports on it.

## Architecture
| Part | Folder | Service |
|---|---|---|
| A1 Text analysis functions | `a1/` | Python (standard library) |
| A2/A4 Analysis endpoint + SHA-256 cache | `a2/` | Cloud Run function + Firestore |
| A3/A5 Web app (upload + `/report`) | `a3/` | Flask |
| A5 Firestore to BigQuery pipeline | `a5/` | Cloud Run function + Cloud Scheduler + BigQuery |
| A6 Infrastructure as code | `terraform/` | Terraform (modules: cloud_function, bigquery, scheduler) |

## Run locally
```
python a1/analysis.py Emma.txt          # A1
cd a3 && pip install -r requirements.txt
python app.py                            # http://127.0.0.1:8080
```

## Deploy everything
```
cd terraform
terraform init
terraform apply
terraform destroy                        # remove everything
