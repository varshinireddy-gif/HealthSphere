# HealthSphere AI — Complete Project Documentation

**Project Title:** HealthSphere AI – Intelligent Patient Triage and Emergency Alert Platform

---

## 1. Project Introduction

Emergency departments and outpatient clinics frequently face overwhelming patient intake volumes, leading to delayed triage decisions and manual administrative bottlenecks. **HealthSphere AI** is an AI-powered healthcare triage and emergency alerting platform designed to analyze patient-reported symptoms through an intelligent conversational interface.

Built with **Python Flask**, **Amazon Bedrock**, **Amazon Lex V2**, **Natural Language Processing (NLP)**, **Amazon DynamoDB**, **Amazon SNS**, and **SMTP**, HealthSphere AI identifies symptoms, classifies urgency into four clinical tiers (**Low**, **Medium**, **High**, **Critical**), delivers contextual health guidance, preserves patient conversation history, and dispatches automatic real-time alerts to medical staff when life-threatening symptoms are detected. When cloud AI services are unavailable or offline, a deterministic negation-aware NLP fallback engine ensures uninterrupted triage safety.

---

## 2. Objectives

1. **Improve Patient Intake Efficiency:** Streamline symptom collection through an intuitive, conversational web chatbot available 24/7.
2. **Automate Emergency Severity Classification:** Categorize patient cases accurately into `Low`, `Medium`, `High`, and `Critical` severity tiers.
3. **Enable Rapid Emergency Response:** Automatically notify medical staff via **SMTP email** and **Amazon SNS** immediately upon detecting `Critical` symptoms.
4. **Reduce Manual Triage Workload:** Present structured symptom summaries, red flags, and alert status on a live clinical staff dashboard.
5. **Ensure High Availability & Resilience:** Guarantee continuous operation via an embedded negation-aware NLP fallback engine and thread-safe in-memory storage fallback when AWS services are unreachable.
6. **Demonstrate Cloud & AI Healthcare Architecture:** Showcase secure integration of AWS managed AI, NLU, NoSQL database, messaging, IAM least-privilege access, and EC2 hosting.

---

## 3. Existing System

In traditional clinical intake workflows:
- Patients wait in physical queues or phone lines before speaking to a triage nurse.
- Symptom intake is recorded manually on paper or disparate forms without automated severity scoring.
- Critical warning signs (e.g., chest pain, stroke signs, airway distress) embedded in free-text descriptions may not trigger immediate staff alerts until manual review.
- Prior symptom chats are rarely structured for rapid clinician review.

### Limitations of the Existing System
- High manual triage workload and human fatigue during peak surges.
- Delayed escalation of time-sensitive emergencies.
- Lack of automated, consistent contextual guidance for low-risk self-care cases.
- No resilient AI-assisted pre-screening layer.

---

## 4. Proposed System

**HealthSphere AI** introduces an automated, cloud-native triage front door:
- **Conversational Symptom Intake:** Patients enter demographics and describe symptoms naturally in a responsive web chat interface.
- **Hybrid AI + Deterministic Safety Analysis:**
  1. **Amazon Lex V2** extracts conversational intents and slots.
  2. **Amazon Bedrock** performs contextual clinical reasoning and generates structured JSON guidance.
  3. **Deterministic NLP Guardrail & Fallback Engine** applies negation-aware pattern matching (`"no chest pain"` is excluded) to guarantee critical red flags are never missed or under-triaged—even if Bedrock is offline.
- **Automated Critical Alerting:** Critical assessments immediately trigger **Amazon SNS** topic notifications and formatted **SMTP HTML/plain-text emails** to medical staff.
- **Persistent Audit Trail:** Patient records, symptom analyses, emergency alerts, and chronological conversation histories are stored in **Amazon DynamoDB** across four dedicated tables.

---

## 5. System Modules

1. **Patient Intake & Chatbot Module (`templates/index.html`, `/api/patients`, `/api/chat`):**
   - Collects patient profile metadata (`full_name`, `age`, `gender`, `contact`, `known_conditions`) and captures free-text symptoms or quick test scenarios.
2. **Amazon Lex V2 NLU Module (`TriageEngine._call_lex_v2`):**
   - Invokes `lexv2-runtime:recognize_text` to classify user intent and capture conversational slots.
3. **Amazon Bedrock & NLP Triage Engine (`TriageEngine._call_bedrock`, `_nlp_fallback_analyze`, `_merge_safety_guardrails`):**
   - Produces structured symptom extraction, severity (`Low`/`Medium`/`High`/`Critical`), confidence score, summary, contextual guidance, and red-flag warnings.
4. **Emergency Alert Dispatcher (`EmergencyAlertDispatcher`):**
   - Sends formatted emergency emails via Python `smtplib` (TLS/SSL) and publishes alerts to Amazon SNS (`SNS_TOPIC_ARN`) whenever `Critical` severity is detected.
5. **DynamoDB Persistence & Fallback Module (`HealthSphereDataStore`):**
   - Reads and writes across 4 DynamoDB tables using `boto3` with automatic Decimal conversion and thread-safe in-memory fallback.
6. **Clinical Staff Dashboard (`templates/dashboard.html`, `/api/dashboard`, `/api/alerts/<id>/acknowledge`):**
   - Displays KPIs, severity breakdown bars, emergency alert logs with one-click acknowledgment, searchable/filterable triage records, and AWS service health telemetry.
7. **Conversation History Explorer (`templates/history.html`, `/api/history`):**
   - Groups messages by `session_id` to show full chronological transcripts and allows resuming any session in the chatbot.

---

## 6. Technologies Used

| Layer | Technology / Service | Purpose |
| :--- | :--- | :--- |
| **Frontend** | HTML5, CSS3, Vanilla JavaScript (embedded in `templates/`) | Responsive UI, animations, AJAX REST calls, local session persistence |
| **Backend** | Python 3.10+, Flask 3.1.0, Gunicorn | Web server, REST APIs, routing, WSGI production runtime |
| **Cloud SDK & Config** | Boto3 1.36+, Botocore, python-dotenv | AWS service integration and environment-based secrets loading |
| **Generative AI** | Amazon Bedrock (`bedrock-runtime` Converse API) | Contextual clinical symptom reasoning & guidance generation |
| **Conversational NLU** | Amazon Lex V2 (`lexv2-runtime`) | Intent recognition and slot extraction |
| **Database** | Amazon DynamoDB | Serverless NoSQL storage for patients, analyses, alerts, history |
| **Notifications** | Amazon SNS + Python `smtplib` (SMTP) | Real-time emergency push/SMS/email alerts to medical staff |
| **Security & Hosting** | AWS IAM, Amazon EC2 (Ubuntu / Amazon Linux) | Least-privilege IAM roles and scalable cloud deployment |

---

## 7. System Architecture

```text
+-------------------------------------------------------------------------+
|                    Patient & Medical Staff Browser                      |
|   [templates/index.html]  [templates/dashboard.html]  [history.html]    |
+------------------------------------+------------------------------------+
                                     | HTTPS / REST JSON
                                     v
+-------------------------------------------------------------------------+
|                  Amazon EC2 / Flask Backend (app.py)                    |
|                                                                         |
|  1. /api/chat ──> TriageEngine                                          |
|                   ├──> Amazon Lex V2 (recognize_text)                   |
|                   ├──> Amazon Bedrock (converse API)                    |
|                   └──> Negation-Aware NLP Safety & Fallback Engine      |
|                                                                         |
|  2. Severity == "Critical" ──> EmergencyAlertDispatcher                 |
|                                ├──> Amazon SNS (sns:Publish)            |
|                                └──> SMTP Mail Server (TLS/SSL)          |
|                                                                         |
|  3. HealthSphereDataStore ──> Amazon DynamoDB (4 Tables)                |
|                               (Auto-fallback to Thread-Safe Memory)     |
+-------------------------------------------------------------------------+
```

---

## 8. DynamoDB Database Design

HealthSphere AI uses **four Amazon DynamoDB tables** (configured in `app.py` via environment variables).

### Table Summary

| # | Table Name | Partition Key (PK) | Sort Key (SK) | Key Attributes |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `HealthSphere_Patients` | `patient_id` (`String`) | — | `full_name`, `age`, `gender`, `contact`, `known_conditions`, `created_at`, `updated_at` |
| 2 | `HealthSphere_SymptomAnalyses` | `analysis_id` (`String`) | — | `patient_id`, `patient_name`, `session_id`, `raw_message`, `identified_symptoms`, `severity`, `confidence_score`, `triage_summary`, `health_guidance`, `red_flags`, `recommended_action`, `ai_source`, `lex_intent`, `timestamp` |
| 3 | `HealthSphere_EmergencyAlerts` | `alert_id` (`String`) | — | `analysis_id`, `patient_id`, `patient_name`, `session_id`, `severity`, `symptoms`, `summary`, `sns_status`, `sns_message_id`, `email_status`, `recipient_email`, `acknowledged`, `timestamp` |
| 4 | `HealthSphere_ConversationHistory` | `session_id` (`String`) | `timestamp` (`String`) | `message_id`, `patient_id`, `patient_name`, `sender`, `message`, `severity`, `ai_source`, `metadata` |

### Manual Steps to Create Tables in AWS Console

1. Sign in to the **AWS Management Console** and select your target region (e.g., `us-east-1`).
2. Open **Amazon DynamoDB** -> click **Tables** -> **Create table**.
3. Create each table with **On-demand** capacity mode (recommended for variable healthcare triage workloads):
   - **Table 1:** Name: `HealthSphere_Patients` | Partition key: `patient_id` (`String`) | Click **Create table**.
   - **Table 2:** Name: `HealthSphere_SymptomAnalyses` | Partition key: `analysis_id` (`String`) | Click **Create table**.
   - **Table 3:** Name: `HealthSphere_EmergencyAlerts` | Partition key: `alert_id` (`String`) | Click **Create table**.
   - **Table 4:** Name: `HealthSphere_ConversationHistory` | Partition key: `session_id` (`String`) | Sort key: `timestamp` (`String`) | Click **Create table**.
4. Wait until all four tables show status **Active**.

---

## 9. Implementation Highlights

### Backend (`app.py`)
- **Zero Hardcoded Secrets:** Credentials are read via `os.getenv(...)` using `python-dotenv` locally, or inherited automatically from an attached EC2 IAM Instance Profile (`AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY` left empty).
- **DynamoDB Type Safety:** Helper functions `to_dynamodb_safe` and `from_dynamodb_safe` automatically convert Python `float` values to `Decimal` and back, avoiding Boto3 serialization errors.
- **Negation-Aware Safety Guardrails:** Regex rule matching inspects a 35-character prefix window for negation cues (`no`, `not`, `without`, `denies`, `never`) so phrases like `"no chest pain"` are not misclassified as cardiac emergencies.
- **Dual-Mode Resilience:** If Bedrock, Lex V2, or DynamoDB is unreachable, `app.py` logs a warning and continues functioning via the NLP fallback engine and in-memory store.

### Frontend (`templates/`)
- All HTML, CSS, and JavaScript live inside `templates/index.html`, `templates/dashboard.html`, and `templates/history.html` with no separate `static/` directory.
- Inline SVG medical iconography avoids external CDN failures.
- `localStorage` preserves the active `session_id` and `patient_id` across navigation between the chatbot, staff dashboard, and conversation history views.

---

## 10. Testing

### Functional & Integration Test Scenarios

| Test ID | Scenario / Input | Expected Severity | Expected Behavior |
| :--- | :--- | :--- | :--- |
| **TC-01** | `"I have a mild headache and runny nose since this morning."` | `Low` | Identifies Mild Headache & Mild Cold symptoms; provides self-care guidance; no emergency alert dispatched. |
| **TC-02** | `"I have a fever of 101 F, sore throat, and persistent cough."` | `Medium` | Identifies Fever & Persistent Cough; advises hydration and clinical review. |
| **TC-03** | `"I have severe abdominal pain and persistent vomiting, cannot keep fluids down."` | `High` | Identifies Severe Abdominal Pain & Persistent Vomiting; advises urgent medical evaluation. |
| **TC-04** | `"I am experiencing severe chest pain and shortness of breath."` | `Critical` | Triggers `Critical` banner in UI, dispatches SNS & SMTP alerts, logs alert in `HealthSphere_EmergencyAlerts`. |
| **TC-05** | `"I have a mild cough and no chest pain."` | `Medium` | Negation check ignores `"chest pain"` due to `"no"`; classifies as `Medium` (`Persistent Cough`), avoiding false emergency alarm. |
| **TC-06** | AWS credentials absent / offline | Fallback Active | `/api/health` reports `local_fallback`; `/api/chat` succeeds using NLP Fallback Engine; UI updates normally. |
| **TC-07** | Staff clicks **Acknowledge** on `/dashboard` | Updated | `POST /api/alerts/<alert_id>/acknowledge` updates `acknowledged=True` and decrements unacknowledged KPI counter. |

---

## 11. Conclusion & Future Scope

HealthSphere AI demonstrates how generative AI (Amazon Bedrock), conversational NLU (Amazon Lex V2), serverless persistence (Amazon DynamoDB), and automated alerting (Amazon SNS + SMTP) can work together in a resilient Flask web platform to modernize patient triage. Its deterministic safety guardrails and offline NLP fallback ensure patient safety and high availability even during cloud disruptions.

**Future Enhancements:**
- Multi-language patient symptom translation via Amazon Translate.
- Voice-based intake using Amazon Transcribe and Amazon Polly.
- EHR integration via HL7 FHIR APIs and role-based staff authentication (Amazon Cognito).
