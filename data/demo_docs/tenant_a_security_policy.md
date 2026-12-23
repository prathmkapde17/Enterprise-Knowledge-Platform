# Acme Synthetic Corp — Security & Access Policy (POL-SEC-101)

## 1. Authentication & Multi-Factor Standard

All Acme employees must authenticate using single sign-on backed by FIDO2 hardware security keys. Password-only login is prohibited for production systems. Session lifetimes for privileged administrative consoles are capped at 20 minutes.

## 2. Exception Approval Workflow

Any temporary deviation from POL-SEC-101 requires a formal Exception Request (`EXC-SEC`) submitted in the Internal Governance Portal. Only the `tenant_admin` security lead may grant a 30-day exception after reviewing compensating controls.

## 3. Data Classification Table

| Classification | Storage Requirement | Access Scope | Retention Period |
| --- | --- | --- | --- |
| Public | Standard TLS bucket | Anyone | 3 years |
| Internal | Encrypted tenant bucket | Active tenant members | 5 years |
| Restricted | KMS-backed encrypted store | Explicit role or user grant | 7 years |
| Critical | Hardware-isolated vault | Break-glass dual custody | 10 years |
