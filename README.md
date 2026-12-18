# HealthSphere AI — Intelligent Patient Triage and Emergency Alert Platform

An AI-powered healthcare triage chatbot and clinical operations dashboard built with **Python Flask**, **Amazon Bedrock**, **Amazon Lex V2**, **Amazon DynamoDB**, **Amazon SNS**, **SMTP**, and a built-in **negation-aware NLP fallback engine**.

> See [DOCUMENTATION.md](./DOCUMENTATION.md) for the complete academic/technical project report (Introduction, Objectives, Existing vs. Proposed System, Architecture, Database Design, Testing, and Conclusion).

---

## Folder Structure

```text
healthsphere-ai/
├── app.py                   # Complete Python Flask backend, AWS Boto3 clients, NLP fallback, SMTP
├── requirements.txt         # Python dependencies
├── .env.example             # Environment variable template (never commit real secrets)
├── .gitignore               # Ignores .env, .venv/, __pycache__/
├── README.md                # Setup, AWS IAM/DynamoDB configuration, and EC2 deployment guide
├── DOCUMENTATION.md         # Complete project documentation
└── templates/               # All HTML, CSS, and JavaScript (no separate static/ folder)
    ├── index.html           # Patient Intake & Intelligent Triage Chatbot
    ├── dashboard.html       # Medical Staff Triage & Emergency Alerts Dashboard
    └── history.html         # Patient Conversation History & Transcript Explorer
```

---

## 1. Local Installation & Execution

### Prerequisites
- Python 3.10 or higher
- `pip`

### Step-by-Step Setup

1. **Navigate to the project directory:**
   ```bash
   cd healthsphere-ai
   ```

2. **Create and activate a virtual environment:**
   - **Windows (PowerShell):**
     ```powershell
     python -m venv .venv
     .\.venv\Scripts\Activate.ps1
     ```
   - **Linux / macOS:**
     ```bash
     python3 -m venv .venv
     source .venv/bin/activate
     ```

3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

4. **Configure environment variables (NO hardcoded secrets):**
   - Copy `.env.example` to `.env`:
     ```bash
     cp .env.example .env
     ```
   - Open `.env` and fill in your values (see **Section 2** below).
   - **Note:** Even if `.env` has no AWS or SMTP credentials yet, HealthSphere AI will start cleanly and run using its **NLP Fallback Engine** and **Thread-Safe In-Memory Store**.

5. **Run the Flask application:**
   ```bash
   python app.py
   ```

6. **Open in browser:**
   - Patient Triage Chatbot: `http://localhost:5000/`
   - Staff Triage & Alerts Dashboard: `http://localhost:5000/dashboard`
   - Conversation History Explorer: `http://localhost:5000/history`
   - Health & AWS Status Endpoint: `http://localhost:5000/api/health`

---

## 2. Where to Insert AWS Credentials & Configuration (Safely)

**Never hardcode AWS keys or SMTP passwords inside `app.py`.**

- **Local Development:** Place credentials inside `.env` (which is excluded by `.gitignore`). `app.py` loads them via `python-dotenv`:
  ```env
  AWS_REGION=us-east-1
  AWS_ACCESS_KEY_ID=your_iam_user_access_key
  AWS_SECRET_ACCESS_KEY=your_iam_user_secret_key

  BEDROCK_MODEL_ID=anthropic.claude-3-haiku-20240307-v1:0
  LEX_BOT_ID=your_lex_bot_id
  LEX_BOT_ALIAS_ID=your_lex_bot_alias_id
  LEX_LOCALE_ID=en_US
  SNS_TOPIC_ARN=arn:aws:sns:us-east-1:123456789012:HealthSphereEmergencyAlerts

  SMTP_SERVER=smtp.gmail.com
  SMTP_PORT=587
  SMTP_USE_TLS=true
  SMTP_USERNAME=your-alert-sender@gmail.com
  SMTP_PASSWORD=your-16-char-app-password
  SMTP_SENDER_EMAIL=your-alert-sender@gmail.com
  ALERT_RECIPIENT_EMAIL=medical-staff@hospital.org
  ```
- **Amazon EC2 Production:** Leave `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` **empty** in `.env` and attach an **IAM Instance Role** to the EC2 instance. `boto3` automatically retrieves temporary rotated credentials from EC2 Instance Metadata.

---

## 3. AWS Service Setup Guide

### A. Create DynamoDB Tables (AWS Console)
1. Open **AWS Console -> DynamoDB -> Tables -> Create table**.
2. Create these 4 tables (Capacity mode: **On-demand**):
   1. `HealthSphere_Patients` — Partition key: `patient_id` (`String`)
   2. `HealthSphere_SymptomAnalyses` — Partition key: `analysis_id` (`String`)
   3. `HealthSphere_EmergencyAlerts` — Partition key: `alert_id` (`String`)
   4. `HealthSphere_ConversationHistory` — Partition key: `session_id` (`String`), Sort key: `timestamp` (`String`)

### B. Enable Amazon Bedrock Model Access
1. Open **AWS Console -> Amazon Bedrock -> Model access** (in your chosen region, e.g., `us-east-1`).
2. Request/enable access to **Anthropic Claude 3 Haiku** (`anthropic.claude-3-haiku-20240307-v1:0`) or **Amazon Nova Lite** (`amazon.nova-lite-v1:0`).
3. Set `BEDROCK_MODEL_ID` in `.env` to match your enabled model.

### C. Configure Amazon Lex V2 (Optional Conversational NLU)
1. Open **AWS Console -> Amazon Lex -> Bots -> Create bot**.
2. Create an English (`en_US`) bot with intents such as `ReportSymptoms`, `EmergencyHelp`, and `Greeting`.
3. Build the bot and create/use an alias (e.g., `ProdAlias`).
4. Copy the **Bot ID** and **Bot Alias ID** into `.env` (`LEX_BOT_ID`, `LEX_BOT_ALIAS_ID`).

### D. Create Amazon SNS Emergency Topic
1. Open **AWS Console -> Amazon SNS -> Topics -> Create topic** (Standard).
2. Name it `HealthSphereEmergencyAlerts`.
3. Create subscriptions (Email or SMS) for on-call medical staff and confirm the subscription link.
4. Copy the **Topic ARN** into `SNS_TOPIC_ARN` in `.env`.

### E. Least-Privilege AWS IAM Policy
Attach this policy to an IAM Role (for EC2) or dedicated IAM User (for local testing):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "HealthSphereDynamoDBAccess",
      "Effect": "Allow",
      "Action": [
        "dynamodb:PutItem",
        "dynamodb:GetItem",
        "dynamodb:UpdateItem",
        "dynamodb:Query",
        "dynamodb:Scan"
      ],
      "Resource": [
        "arn:aws:dynamodb:*:*:table/HealthSphere_Patients",
        "arn:aws:dynamodb:*:*:table/HealthSphere_SymptomAnalyses",
        "arn:aws:dynamodb:*:*:table/HealthSphere_EmergencyAlerts",
        "arn:aws:dynamodb:*:*:table/HealthSphere_ConversationHistory"
      ]
    },
    {
      "Sid": "HealthSphereBedrockAccess",
      "Effect": "Allow",
      "Action": [
        "bedrock:InvokeModel",
        "bedrock:InvokeModelWithResponseStream"
      ],
      "Resource": "*"
    },
    {
      "Sid": "HealthSphereLexAccess",
      "Effect": "Allow",
      "Action": [
        "lex:RecognizeText"
      ],
      "Resource": "arn:aws:lex:*:*:bot-alias/*"
    },
    {
      "Sid": "HealthSphereSNSEmergencyPublish",
      "Effect": "Allow",
      "Action": [
        "sns:Publish"
      ],
      "Resource": "arn:aws:sns:*:*:HealthSphereEmergencyAlerts"
    }
  ]
}
```

---

## 4. Amazon EC2 Deployment Procedure (Ubuntu 22.04 / 24.04)

1. **Launch EC2 Instance:**
   - AMI: Ubuntu Server 22.04/24.04 LTS (`t3.small` or `t3.micro`).
   - Security Group: Allow inbound TCP `22` (SSH from your IP), `80` (HTTP), and `443` (HTTPS).
   - IAM Instance Profile: Attach the IAM Role created with the policy above.

2. **Install system packages & clone project:**
   ```bash
   sudo apt update && sudo apt install -y python3-venv python3-pip nginx
   cd /opt
   sudo git clone <your-repo-url> healthsphere-ai
   sudo chown -R $USER:$USER /opt/healthsphere-ai
   cd /opt/healthsphere-ai
   ```

3. **Set up Python environment & `.env`:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   nano .env   # Set FLASK_SECRET_KEY, BEDROCK_MODEL_ID, SNS_TOPIC_ARN, SMTP_* (leave AWS keys blank!)
   ```

4. **Create `systemd` service (`/etc/systemd/system/healthsphere.service`):**
   ```ini
   [Unit]
   Description=HealthSphere AI Flask Service
   After=network.target

   [Service]
   User=ubuntu
   WorkingDirectory=/opt/healthsphere-ai
   EnvironmentFile=/opt/healthsphere-ai/.env
   ExecStart=/opt/healthsphere-ai/.venv/bin/gunicorn --workers 3 --bind 127.0.0.1:5000 app:app
   Restart=always

   [Install]
   WantedBy=multi-user.target
   ```

   Enable and start:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable healthsphere
   sudo systemctl start healthsphere
   sudo systemctl status healthsphere
   ```

5. **Configure Nginx Reverse Proxy (`/etc/nginx/sites-available/healthsphere`):**
   ```nginx
   server {
       listen 80;
       server_name _;

       location / {
           proxy_pass http://127.0.0.1:5000;
           proxy_set_header Host $host;
           proxy_set_header X-Real-IP $remote_addr;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
           proxy_set_header X-Forwarded-Proto $scheme;
       }
   }
   ```

   Enable site and restart Nginx:
   ```bash
   sudo ln -s /etc/nginx/sites-available/healthsphere /etc/nginx/sites-enabled/
   sudo rm -f /etc/nginx/sites-enabled/default
   sudo nginx -t && sudo systemctl restart nginx
   ```

Your HealthSphere AI platform is now live on `http://<EC2-PUBLIC-IP>/`!
