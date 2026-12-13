# Track T1 — Kirana Merchant Validation & Pilot Observation Script (Phase 1)

**Scope:** 3–5 partner kirana stores during counter hours  
**Objective:** Validate resilient voice billing, disambiguation chips, Khata credit warnings, and offline catalog search before Phase 2 ("Maal Aaya" & "Nahi Tha") rollout.

## 1. Observation Checklist (Per Shop Visit, 45 Minutes)
1. **Voice Counter Usage:** Count voice bills started vs total counter transactions (`voice_ratio`).
2. **Correction Rate:** Count how often merchant taps a disambiguation chip vs edits quantity/SKU manually (`correction_rate`).
3. **Offline/Flaky Network Recovery:** Observe Web Speech `network` error transition to `MediaRecorder` upload fallback and IndexedDB catalog quick-search during signal drops.
4. **Credit-Risk Reaction:** Note merchant reaction when `#draft-credit-warning-badge` alerts on `> ₹500` & `> 14 days` overdue Khata customers.
5. **Phase 2 Data Health Adoption (`Maal Aaya` & `Nahi Tha`):** Observe `#btn-quick-maal-aaya` / voice *"24 fortune tel aaya rate 135"* and 1-tap `#btn-quick-nahi-tha` / *"Hide and Seek maanga, nahi tha"* usage during busy hours (`adoption-metrics` check).

## 2. Success Thresholds (T1 Phase 1–2 Exit Signal)
- Voice counter bills logged per active shop/day: `>= 10`
- Manual SKU correction rate on matched items: `<= 20%`
- Voice fallback latency on offline parser (`local_parser`): `< 200ms` p95
- Qualitative check: Store owner understands disambiguation chips and credit-risk warning without assistance.

## 3. Short Merchant Interview Prompts (Hinglish / Marathi)
1. *"Chotu jab do cheezon me confuse hua (jaise 'tel'), kya screen pe option dabana aasaan tha?"*
2. *"Customer ka purana udhaar 14 din se zyada baaki ho toh red badge bill ke upar dikhna helpful hai ya disturb karta hai?"*
3. *"Jab dukaan me net slow tha, kya purane items search karne me koi dikkat aayi?"*
