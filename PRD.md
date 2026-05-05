 # Product Requirements Document: Health-Core CDSS
 
 ## 1. Problem Statement
 **Industry Vertical:** Healthcare / Digital Health
 **The Bottleneck:** Traditional triage systems are either manual (high human cost) or static (simple forms). This leads to "triage fatigue" in ERs and delayed mental health interventions. 
 **The Solution:** A multi-agent Clinical Decision Support System (CDSS) that uses agentic reasoning to bridge the gap between initial symptom reporting and professional medical advice.
 
 ## 2. User Personas
 ### **Persona 1: The Patient (Primary User)**
 * **Role:** Individual seeking immediate medical or psychological guidance.
 * **Goal:** To receive an accurate, grounded assessment of their condition and clear "next steps."
 * **Pain Point:** Anxiety during medical uncertainty and long wait times for specialist appointments.
 
 ### **Persona 2: The Clinical Supervisor (Human-in-the-Loop)**
 * **Role:** Licensed Physician or Psychiatrist.
 * **Goal:** To review high-risk AI assessments and approve prescriptions or referrals.
 * **Pain Point:** Spending excessive time on routine intake tasks rather than complex clinical work.
 
 ## 3. The Agentic Boundary
 * **Perceive:** The system extracts symptoms from natural language, retrieves the patient's Longitudinal Health Record (LHR), and processes biometric data (e.g., heart rate).
 * **Reason:** Uses LangGraph logic to categorize the urgency (Emergency vs. Stable) and domain (Physical vs. Mental).
 * **Execute:** Calls external tools to schedule follow-up appointments, triggers emergency alerts, or generates a Care Plan.
 
 ## 4. Success Metrics
 * **Triage Accuracy:** >90% alignment between AI routing and human clinician benchmarks.
 * **Safety:** 0% False Negatives on "Red Flag" (emergency) detections.
 * **Efficiency:** Reduce the average "time-to-assessment" from hours to seconds.
