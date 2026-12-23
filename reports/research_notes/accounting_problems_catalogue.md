# Catalogue of Real Accounting Problems (Indian small business) — for agent and test design

Prepared: 14 Dec 2026. Scope: sole proprietors and small companies, GST-registered, Indian GAAP (AS) / Schedule III, with notes on Ind AS where relevant.

## How to read this file

- Each problem has: **(a)** what it is, **(b)** tiny rupee example, **(c)** how an accountant finds it, **(d)** how to fix it / correcting entry, **(e)** rule or standard, **(f)** can an AI agent catch it, and what data it needs, **(g)** sources.
- Source tags like **[S3]** point to the list at the end. Sources marked **(read)** were opened and read in full or in large part. Sources marked **(snippet)** were seen only as search-result summaries — treat facts from them as "needs checking".
- **[U]** = uncertain / not confirmed from a primary source. Please verify before using in the thesis.
- **[GK]** = standard textbook accounting knowledge used for the example or entry, not taken from a source read in this session.
- All rupee examples are **my own illustrations**, not from sources.
- "Importance" in the table is **my judgement** (how often it happens in small-business books × how much money/risk), not a measured statistic.

## Three law changes you must know first (they affect the pipeline)

1. **New Income-tax Act, 2025 is in force from 1 April 2026.** Old section numbers (194C, 194J, 194Q, 43B(h)) still apply to FY 2025-26 and earlier, but from 1 April 2026 TDS on non-salary payments sits in **section 393** (tables with serial numbers and payment codes), and old s.43B(h) became **s.37(2)(g)** [S8 read, S10 read]. The agent must pick section numbers by transaction date.
2. **GST Invoice Management System (IMS):** the recipient can Accept / Reject / keep Pending each supplier invoice; no action = deemed accepted when GSTR-2B is generated; Pending items do not enter GSTR-2B [S29 snippet]. ITC now depends on IMS action as well as supplier filing.
3. **GST credit notes and post-sale discounts:** from 1 Oct 2025 the supplier cannot reduce output tax on a credit note unless the registered recipient has reversed the matching ITC; from 1 Nov 2026 a s.15(3)(b) discount is an express ground to issue a s.34 credit note (Finance Act 2026) [S4 read].

---

## Summary table

| ID | Problem | Area | Importance (judgement) | Auto-detectable? | Data needed |
|---|---|---|---|---|---|
| A1 | Payment/receipt in transit (timing) | Party reco | High | Yes | Our ledger, party statement, bank statement with UTR/dates |
| A2 | Invoice in one side's books only | Party reco | High | Yes | Party statement/ledger, our ledger, GSTR-2B/IMS |
| A3 | Wrong amount / transposition | Party reco | High | Yes | Invoice image + booked entry; party statement |
| A4 | Invoice posted to wrong party | Party reco | Medium | Yes (partly) | GSTIN/PAN on invoice vs party master |
| A5 | Duplicate invoice booking | Party reco / fraud | High | Yes | Full invoice history, normalised invoice numbers |
| A6 | Credit/debit note on one side only | Party reco / GST | High | Yes | Party statement, GSTR-2B/IMS credit notes |
| A7 | Discount (cash/trade/post-sale) not recorded or disputed | Party reco / GST | Medium | Partly | Payment terms, receipts, credit notes |
| A8 | Customer deducted TDS (short receipt) / TDS missing in 26AS | Party reco / IT | High | Yes | Bank receipts, invoices, Form 26AS/AIS, Form 16A |
| A9 | Unallocated advances / on-account payments | Party reco | High | Yes | Receipts/payments, open invoices |
| A10 | Goods in transit at year end | Party reco / cut-off | Medium | Partly | Dispatch/GRN dates, e-way bills, invoices |
| A11 | Forex difference on foreign party | Party reco / AS 11 | Low (for small firms) | Yes | Currency amounts, rates on transaction & closing dates |
| A12 | Balance confirmation not obtained / not agreeing | Party reco / audit | High at year end | Yes (process) | Confirmations from parties, ledger at cut-off |
| B1 | Supplier did not file GSTR-1 → ITC missing in 2B | GST | Very high | Yes | Purchase register, GSTR-2B |
| B2 | Wrong GSTIN on invoice | GST | Medium | Yes | Invoice GSTIN, 2B, own GSTIN list |
| B3 | IGST vs CGST+SGST (place of supply) mismatch | GST | Medium | Yes | Supplier & our state codes, place of supply, 2B |
| B4 | Invoice no./date/value mismatch, invoice in next month's 2B | GST | High | Yes | PR, 2B for several months |
| B5 | IMS action wrong (wrongly accepted / rejected / pending) | GST | Medium-High | Yes | IMS data, PR, GRN |
| B6 | GSTR-1 vs GSTR-3B vs books (output); 3B ITC vs 2B | GST | High | Yes | Sales register, GSTR-1, GSTR-3B, 2B |
| B7 | Blocked credit claimed (s.17(5)) | GST | High | Yes (rule-based + judgement) | Expense nature/HSN/SAC, account head |
| B8 | RCM not paid / ITC on RCM wrong | GST | Medium | Partly | Supplier type, service category, notifications |
| B9 | ITC not reversed when supplier unpaid > 180 days | GST | High | Yes | Invoice dates, payments, ITC taken |
| B10 | ITC claimed after s.16(4) time limit | GST | Medium | Yes | Invoice FY, claim date, annual return date |
| B11 | Credit note / post-sale discount GST treatment | GST | Medium | Yes | Credit notes, ITC reversal, dates |
| B12 | E-invoice (IRN) / e-way bill missing or mismatched | GST | Medium | Yes | AATO, IRN data, e-way bills, GSTR-1 |
| B13 | Fake invoices / bogus suppliers / circular trading | GST / fraud | Low frequency, very high impact | Partly | GSTIN status, e-way bill, GRN, payments trail |
| C1 | MSE payable not paid within 15/45 days (43B(h) / 37(2)(g)) | Income tax | High | Yes | Udyam status, agreement terms, invoice & payment dates |
| C2 | TDS not deducted / wrong section (194Q, 194C, 194J → s.393) | Income tax | High | Yes (rule-based) | Party PAN, nature of payment, cumulative totals, turnover |
| C3 | Books vs 26AS/AIS mismatch | Income tax | High | Yes | 26AS/AIS download, books |
| C4 | Employee PF/ESI deposited late | Income tax / payroll | Medium | Yes | Payroll, challan dates, statutory due dates |
| C5 | Cash payment above ₹10,000 / cash receipt ≥ ₹2 lakh | Income tax | Medium | Yes | Cash book with party and date |
| D1 | Cheques issued not presented | Bank | Very high | Yes | Cash book, bank statement |
| D2 | Cheques deposited not credited | Bank | Very high | Yes | Cash book, bank statement |
| D3 | Bank charges / interest / standing instructions not in books | Bank | Very high | Yes | Bank statement |
| D4 | Direct customer deposits / unidentified receipts | Bank | High | Partly | Bank narration, open invoices, party master |
| D5 | Dishonoured cheques / bills | Bank | Medium | Yes | Bank statement return entries |
| D6 | Errors in cash book or by bank | Bank | Medium | Yes | Both records, source vouchers |
| D7 | Duplicate bank entries (statement imported twice) | Bank | Medium | Yes | Transaction IDs/UTR, dates, amounts |
| D8 | UPI / payment-gateway settlement batching and fees | Bank | High for retail | Partly | Gateway reports, bank narration, invoices |
| E1 | Error of omission (complete/partial) | Errors | High | Partly | Source documents vs ledger |
| E2 | Error of commission (wrong account/amount/side/casting) | Errors | High | Yes (mostly) | Vouchers, ledgers |
| E3 | Error of principle (capital vs revenue etc.) | Errors | High | Partly (judgement) | Invoice description, amount, asset policy |
| E4 | Compensating errors | Errors | Low | Hard | Item-level re-check |
| E5 | Transposition / slide errors | Errors | Medium | Yes | Difference divisible by 9 test, source docs |
| E6 | Suspense account and rectification in later year | Errors | Medium | Yes | TB, suspense ledger, prior-year data |
| F1 | Stock not at lower of cost and NRV / obsolete stock | Year-end | High | Partly | Item-wise cost, selling prices, ageing |
| F2 | Depreciation errors / change in life or method | Year-end | High | Yes | Fixed asset register |
| F3 | Capital vs revenue judgement on repairs | Year-end | High | Partly | Invoice description, amount, asset effect |
| F4 | Revaluation of PPE (AS 10 / Ind AS 16) | Year-end | Low (small firms) | Partly | Valuer report, class-wise register |
| F5 | Impairment (AS 28) | Year-end | Low-Medium | Partly | Indicators, cash flow estimates |
| F6 | Provisions & contingencies (AS 29) | Year-end | Medium | Partly | Legal cases, warranty data, contracts |
| F7 | Prior-period items (AS 5) | Year-end | Medium | Yes | Prior-year books, current entries with old dates |
| F8 | Events after balance sheet date (AS 4) | Year-end | Medium | Partly | Post-year-end receipts, news, approvals date |
| F9 | Bad / doubtful debts | Year-end | High | Yes | Receivable ageing, receipts, customer status |
| G1 | Sales/purchase cut-off errors; GRNI | Cut-off | High | Yes | Dispatch notes, GRNs, invoice dates |
| G2 | Accruals and prepaid expenses missed | Cut-off | High | Yes | Recurring expense patterns, contracts |
| G3 | Branch / inter-company not agreeing | Inter-unit | Medium | Yes | Both sets of books |
| G4 | Petty cash shortages, unvouchered spending | Cash | Medium | Partly | Petty cash book, vouchers, counts |
| G5 | Payroll errors (PF/ESI/TDS on salary) | Payroll | Medium | Yes | Payroll, challans |
| G6 | Related-party transactions not identified/disclosed | Disclosure | Medium | Partly | List of relatives/KMP entities, PAN/GSTIN links |
| G7 | MSME dues and payables ageing (Schedule III) | Disclosure | High for companies | Yes | Udyam status, invoice dates, disputes |
| H1 | Duplicate payments; dirty vendor master | Fraud/controls | High | Yes | Payment history, vendor master, bank details |
| H2 | Fictitious vendors, fake invoices, round-tripping | Fraud | Low freq., high impact | Partly | GSTIN status, addresses, bank accounts, e-way bills |
| H3 | Unusual/manual journal entries, management override | Fraud | Medium | Yes | JE log with user, time, account, narration |
| H4 | No maker-checker / segregation of duties | Controls | High in small firms | Yes (from logs) | User roles, audit trail |

---

## A. Vendor / customer (party) mismatches

**How party-ledger reconciliation works (general method)** [S6 read]: (1) compare our balance for the party with the party's statement; (2) if different, find the cause — timing differences, misallocated invoices, unprocessed credit/debit notes, discount errors, transposition errors; (3) start from our balance, adjust for our errors and timing items, arrive at a reconciled balance; (4) compare with the party's statement — should agree. Indian practice adds GST (GSTR-2B) and TDS as common causes [S44 snippet]. Year-end balance confirmation signed by the party is evidence auditors look for; freeze the ledger at the cut-off date [S44 snippet].

### A1. Payment or receipt in transit (timing difference)
- (a) We paid on 31 March; supplier receives it in April. Our books show lower dues than their statement. Not an error — just timing [S6].
- (b) Our ledger: owe Om Electricals ₹65,000. Their statement: ₹75,000. We sent ₹10,000 by cheque on 31-Mar, not yet received by them.
- (c) Match payments near the date against the party statement; check UTR/cheque number and bank debit date [S6, S44].
- (d) No entry in our books. Show as reconciling item. Supplier will record on receipt.
- (e) General reconciliation practice [S6].
- (f) **Yes.** Needs our ledger, party statement (PDF/Excel), bank statement with UTR. Rule: amount difference equals a payment dated within N days before cut-off and absent from party statement.
- (g) [S6 read], [S44 snippet].

### A2. Invoice recorded by only one side
- (a) Supplier has billed but invoice not yet booked by us (lost, awaiting approval, goods not accepted), or we booked an invoice the supplier never issued/cancelled.
- (b) Supplier statement shows invoice WC/112 for ₹1,18,000 (₹1,00,000 + 18% GST); not in our purchase register.
- (c) Line-by-line match of statement vs ledger; also compare purchase register with GSTR-2B "missing in books" list [S25 read]. An invoice missing in buyer's books may be awaiting receipt confirmation — verify the obligation before posting [S44 snippet].
- (d) If goods/services received: Dr Purchases ₹1,00,000, Dr Input CGST ₹9,000, Dr Input SGST ₹9,000, Cr Western Cables ₹1,18,000 [GK]. If not received: ask supplier for credit note.
- (e) ITC conditions s.16(2) (possession of invoice, receipt of goods, supplier reported it in GSTR-1, 2B communicated) [S3 read].
- (f) **Yes.** Data: party statement, purchase register, GSTR-2B/IMS. Agent output: list "in 2B, not in books" and "in books, not in 2B".
- (g) [S3 read], [S25 read], [S44 snippet].

### A3. Wrong amount / transposition error
- (a) Figures keyed wrongly, e.g. digits swapped.
- (b) Invoice net ₹41,500 entered as ₹14,500. With 18% GST, gross should be ₹48,970, booked ₹17,110; difference ₹31,860. (ACCA's example has the same pattern: 415 entered as 145 [S6].)
- (c) Difference that is divisible by 9 hints at a transposition [GK]; compare booked figure with invoice image.
- (d) Dr Purchases ₹27,000, Dr Input CGST ₹2,430, Dr Input SGST ₹2,430, Cr Supplier ₹31,860 [GK].
- (e) Error of commission (see E2) [S11 read].
- (f) **Yes.** Our pipeline already reads invoice fields — compare OCR amount with ledger amount; flag mismatches and "divisible by 9" differences.
- (g) [S6 read], [S11 read].

### A4. Invoice posted to the wrong party (misallocation)
- (a) Invoice of Royal Traders posted to Royal Enterprises (similar names). One party over-stated, another under-stated; trial balance still agrees.
- (b) ₹23,600 sale to Royal Traders posted to Royal Enterprises.
- (c) Party statement disagreement; GSTIN on invoice not equal to GSTIN of ledger party. Misallocated invoices are a listed cause in ACCA guidance [S6].
- (d) Dr Royal Traders ₹23,600, Cr Royal Enterprises ₹23,600 [GK].
- (e) Error of commission [S11].
- (f) **Yes (mostly).** Match by GSTIN/PAN, not by name. Data: party master with GSTIN, invoice GSTIN.
- (g) [S6 read], [S11 read].

### A5. Duplicate invoice booking
- (a) Same invoice entered twice (e.g., received by email and paper; number typed as "INV-5521" and "5521"). Inflates payable and may lead to duplicate payment [S27 snippet, S44 snippet].
- (b) Invoice P-05 of ₹59,000 booked twice → payable over-stated by ₹59,000 and ITC double-claimed (₹9,000).
- (c) Normalise invoice numbers (remove "/", "-", leading zeros, FY) and compare vendor + amount + date; ERPNext compares bill numbers after removing "/", "-", leading zeros and financial year [S25 read]. Exact-match checks miss "fuzzy" duplicates and many ERPs only check open items [S27 snippet].
- (d) Reverse the duplicate: Dr Supplier ₹59,000, Cr Purchases ₹50,000, Cr Input CGST ₹4,500, Cr Input SGST ₹4,500 [GK].
- (e) Internal control; GST ITC allowed only once per invoice [GK].
- (f) **Yes — high value test case.** Data: full invoice history (not only open items), normalised keys, document hash of the PDF.
- (g) [S25 read], [S27 snippet], [S44 snippet].

### A6. Credit / debit note recorded by one side only
- (a) Supplier issued a credit note for return/rate difference; we did not book it (or vice versa).
- (b) Royal Traders issued CN-01 for ₹11,800 (goods returned); our ledger still shows full invoice.
- (c) Party statement; credit notes appear in GSTR-2B/IMS. Under the earlier IMS mechanism a credit note could not be kept pending and accepting it reversed ITC in 2B [S29 snippet].
- (d) Dr Supplier ₹11,800, Cr Purchase Returns ₹10,000, Cr Input CGST ₹900, Cr Input SGST ₹900 [GK].
- (e) s.34 CGST: supplier must declare credit note by 30 Nov after FY end or annual return date, whichever is earlier; from 1 Oct 2025 supplier can't reduce output tax unless the registered recipient has reversed the ITC [S4 read].
- (f) **Yes.** Data: party statement, IMS/2B credit-note section, our debit/credit note register.
- (g) [S4 read], [S6 read], [S29 snippet].

### A7. Discounts (cash / trade / post-sale) not recorded or disputed
- (a) Customer pays less, claiming early-payment discount; or supplier gives year-end volume discount by credit note.
- (b) Invoice ₹1,00,000; customer pays ₹98,000 claiming 2% cash discount. Our books show ₹2,000 still receivable.
- (c) Short receipts against invoices; compare with payment terms [S6 lists discounts not recorded correctly as a cause].
- (d) If agreed: Dr Discount Allowed ₹2,000, Cr Customer ₹2,000 [GK]. If GST value is to be reduced, a s.34 credit note is needed.
- (e) **GST:** From 1 Nov 2026 a discount under s.15(3)(b) is a ground for issuing a credit note under s.34 [S4 read]; commentary says the old "prior agreement" condition was removed and recipient ITC reversal is required [S48 snippet — U]. For pre-Nov-2026 transactions, older circulars took different views [snippet — U].
- (f) **Partly.** Agent can spot short receipts and match to terms; whether discount is agreed needs human confirmation.
- (g) [S4 read], [S6 read], [S48 snippet].

### A8. Customer deducted TDS; or TDS missing in 26AS
- (a) Customer pays invoice minus TDS. If we don't book TDS receivable, the customer's balance looks unpaid. Also the customer may deduct but file late/wrongly so credit is missing in Form 26AS.
- (b) Zoho's example: ₹10,000 sale, ₹1,000 TDS → Dr Bank ₹9,000, Dr TDS receivable ₹1,000, Cr Customer/Income ₹10,000 [S9 read].
- (c) Compare receipts with invoices net of TDS; reconcile books ↔ Form 26AS ↔ Form 16A [S9 read]. 26AS shows TDS only after the deductor files its TDS return [S9 read].
- (d) Book TDS receivable. If 26AS is wrong: ask deductor to file a correction statement / challan correction on TRACES [S9 read].
- (e) TDS provisions (old 1961 Act sections; from 1 Apr 2026 s.393 of Income-tax Act 2025) [S8 read].
- (f) **Yes.** Data: bank receipts, invoices, 26AS/AIS export, TDS rate table by section and date.
- (g) [S9 read], [S8 read], [S40 snippet].

### A9. Advances and unallocated on-account payments
- (a) Payment received/made before invoice, or lump sums not matched to invoices. Party balance correct in total but invoice-wise ageing wrong; MSME 45-day tracking and 180-day ITC tracking become wrong.
- (b) Customer pays ₹50,000 advance on 20-Mar; invoice ₹59,000 on 5-Apr.
- (c) Advance/receipt not linked to any invoice; check allocation against advance ledger and contract terms [S44 snippet].
- (d) Link advance against invoice (bill-wise allocation). GST on advances for goods/services has its own rules [U — not researched in this session].
- (e) Practice [S44].
- (f) **Yes.** FIFO or reference-based allocation suggestions; human approves.
- (g) [S44 snippet].

### A10. Goods in transit at year end
- (a) Supplier invoices and dispatches on 30 March; goods reach us 3 April. Supplier shows a debtor; we may have no liability or stock recorded.
- (b) ₹2,36,000 invoice dated 30-Mar; GRN 3-Apr.
- (c) Compare invoice/e-way bill dates with GRN dates near year end (see G1) [S33 snippet].
- (d) Depends on terms of delivery (when ownership passes) [GK]. If ownership passed: Dr Goods in transit (stock), Dr ITC [U — ITC needs receipt of goods per s.16(2)(b) S3], Cr Supplier.
- (e) Cut-off principles [S33]; ITC needs receipt of goods [S3 read].
- (f) **Partly.** Needs delivery terms.
- (g) [S3 read], [S33 snippet].

### A11. Foreign exchange differences on party balances
- (a) Import creditor in USD; rate changes between invoice date, year end and payment.
- (b) Illustration (from search summary arithmetic, not a source example): USD 10,000 creditor at ₹83 = ₹8,30,000; year-end rate ₹84 → restate to ₹8,40,000, loss ₹10,000 to P&L [S37 snippet].
- (c) Foreign-currency parties listed; restate at closing rate.
- (d) Dr Exchange loss ₹10,000, Cr Creditor ₹10,000 [GK].
- (e) AS 11: monetary items at closing rate; differences to P&L in the period they arise [S37 snippet — U, check text].
- (f) **Yes.** Needs currency amount and RBI/bank rates.
- (g) [S37 snippet].

### A12. Balance confirmation (external confirmation)
- (a) At year end auditors (or the accountant) ask parties to confirm balances. Silence is not confirmation; differences must be explained.
- (b) We show ₹4,20,000 due from Chennai Power House; they confirm ₹3,90,000 → explain ₹30,000.
- (c) SA 505: positive confirmation = party must reply; no reply → alternative procedures (later receipts, invoices, dispatch records) [S22 read]. Management cannot refuse requests only for commercial reasons without valid reason [S22 read]. Negative confirmations give less persuasive evidence [snippet].
- (d) Reconcile difference (items A1–A11); book corrections for our errors only.
- (e) SA 505; SA 705 if evidence insufficient [S22 read].
- (f) **Yes (process).** Agent can generate confirmation letters, track replies, and pre-reconcile differences.
- (g) [S22 read].

---

## B. GST problems

### B1. Supplier did not file GSTR-1 → invoice missing in GSTR-2B
- (a) We have a valid invoice and paid GST to the supplier, but supplier did not report it, so no ITC.
- (b) Invoice ₹1,00,000 + IGST ₹18,000 in books; not in 2B → ₹18,000 ITC not available now.
- (c) Purchase register vs GSTR-2B reconciliation ("only in books") [S25 read].
- (d) Do not claim ITC; follow up supplier; claim when it appears in 2B (within s.16(4) limit). If claimed in 3B, DRC-01C intimation may come (Rule 88D) [S30 snippet].
- (e) **s.16(2)(aa)** (w.e.f. 1 Jan 2022): supplier must report invoice and it must be communicated [S3 read]. **Rule 36(4):** no ITC unless supplier furnished details in GSTR-1/IFF and ITC is communicated in GSTR-2B [S1 read].
- (f) **Yes.** Data: PR, monthly GSTR-2B JSON. Standard matching fields: supplier GSTIN, invoice no., date, taxable value, tax split, place of supply [S25 read].
- (g) [S1 read], [S3 read], [S25 read], [S30 snippet].

### B2. Wrong GSTIN
- (a) Supplier quoted wrong GSTIN (ours or theirs), or we booked under wrong GSTIN when we have several registrations.
- (b) Invoice addressed to our Karnataka GSTIN but we are buying for Tamil Nadu unit.
- (c) Invoice appears in 2B of another registration or is missing [S25 read].
- (d) Ask supplier to amend GSTR-1; correct party master [S25].
- (e) s.16(2)(aa) [S3].
- (f) **Yes.** Validate GSTIN format/check digit and match to master.
- (g) [S25 read].

### B3. IGST vs CGST+SGST (place of supply)
- (a) Supplier charged IGST but books show CGST+SGST (or vice versa) — usually different place of supply.
- (b) Intra-state purchase ₹50,000; supplier charged IGST ₹9,000 instead of CGST ₹4,500 + SGST ₹4,500.
- (c) Tax-head mismatch in 2B reconciliation [S25 read].
- (d) Review place of supply on the invoice; if supplier is wrong, ask for correction (credit note + new invoice). Wrong tax head cannot simply be "swapped" by the buyer [GK].
- (e) Place-of-supply rules (IGST Act) — not researched in detail here [U].
- (f) **Yes.** Compare supplier state code (first two digits of GSTIN), our state code and tax type.
- (g) [S25 read].

### B4. Invoice number / date / value mismatch; filed in next month
- (a) Small differences (format of invoice number, date typo, rounding) or supplier filed late so invoice shows in the next month's 2B.
- (b) "WC/24-25/0112" vs "112"; dates 28-Mar vs 03-Apr.
- (c) ERPNext suggests a match when bill numbers agree after removing "/", "-", leading zeros and FY; differences ≤ ₹1 become suggested matches; dates more than 10 days apart are not auto-matched [S25 read].
- (d) Accept suggested matches after review; correct own data; track carry-forward items to later 2B.
- (e) s.16(2)(aa), Rule 36(4) [S1, S3].
- (f) **Yes.** Fuzzy matching with tolerance; multi-month window.
- (g) [S25 read].

### B5. IMS actions (Accept / Reject / Pending)
- (a) Wrongly accepting an invoice for goods not received, or rejecting a valid one, or leaving items pending.
- (b) Supplier uploads ₹2,00,000 invoice for goods still not received; no action → deemed accepted → ₹36,000 ITC auto-flows.
- (c) Compare IMS list with GRNs and PR before the 14th [S29 snippet].
- (d) Mark Pending/Reject as appropriate; if action after 2B generation (14th) and before 3B, recompute 2B [S29 snippet].
- (e) IMS (GSTN functionality); pending items must be resolved within s.16(4) deadline [S29 snippet — U].
- (f) **Yes.** Agent can propose Accept/Reject/Pending using PR + GRN evidence; human confirms.
- (g) [S29 snippet].

### B6. Output and ITC return mismatches (GSTR-1 vs 3B vs books; 3B ITC vs 2B)
- (a) Sales reported in GSTR-1 differ from tax paid in GSTR-3B; or ITC claimed in 3B exceeds 2B.
- (b) GSTR-1 tax ₹1,80,000; 3B paid ₹1,62,000 → ₹18,000 short.
- (c) Monthly three-way reconciliation; portal intimations DRC-01B (Rule 88C) and DRC-01C (Rule 88D) [S30 snippet].
- (d) Pay difference with interest via DRC-03 or explain on portal [S30 snippet].
- (e) Rule 88C (liability GSTR-1 vs 3B), Rule 88D (ITC 2B vs 3B, inserted by Notification 38/2023) [S30 snippet — effective-status details U].
- (f) **Yes.** Data: sales register, GSTR-1, 3B, 2B.
- (g) [S30 snippet].

### B7. Blocked credits under s.17(5)
- (a) ITC claimed on items where law blocks it.
- (b) Staff lunch catering ₹20,000 + GST ₹1,000 claimed as ITC; or GST on car (≤13 seats) for director use.
- (c) Review expense heads/HSN-SAC against the blocked list [S7 read].
- (d) Reverse ITC: Dr Expense (or asset) ₹1,000, Cr Input GST ₹1,000 [GK].
- (e) s.17(5): (a) motor vehicles ≤13 persons (with exceptions), (aa) vessels/aircraft, (b) food & beverages, outdoor catering, beauty, health, club membership, travel benefits to employees (exceptions incl. legal obligation to provide to employees), (c) works contract for immovable property (except further works contract supply), (d) goods/services for own construction of immovable property, (e) composition supplies, (f) non-resident taxable person (except imports), (g) personal consumption, (h) goods lost, stolen, destroyed, written off, gifts/free samples, (i) tax paid under ss.74, 129, 130 [S7 read].
- (f) **Yes (rule-based + judgement).** Our account-decision step can tag blocked categories; borderline cases (e.g., vehicle used for business transport) need a human.
- (g) [S7 read].

### B8. Reverse charge (RCM) not paid, or wrong ITC
- (a) Recipient must pay GST on notified supplies (e.g., GTA, legal services) but books do not record it.
- (b) Advocate fee ₹50,000 → RCM GST ₹9,000 (at 18%) payable in cash; ITC then claimable if eligible [GK for rate].
- (c) Scan expenses by supplier type/service category.
- (d) Dr Input GST (RCM) ₹9,000, Cr GST payable (RCM) ₹9,000; pay through electronic cash ledger — RCM liability cannot be paid using ITC [S24 read].
- (e) s.9(3) notified categories; s.9(4) supplies from unregistered persons — the 2017 flyer describes the original broad s.9(4), but later commentary says s.9(4) now applies only in notified cases (e.g., real-estate promoters) [S24 read; S47 snippet — U]. Self-invoice and payment voucher under s.31(3)(f)/(g) [snippet].
- (f) **Partly.** Needs a maintained list of notified RCM categories and GTA forward-charge option status.
- (g) [S24 read], [S47 snippet].

### B9. ITC reversal when supplier not paid within 180 days
- (a) If we don't pay supplier (value + tax) within 180 days of invoice date, ITC must be paid back with interest; re-claim allowed after payment.
- (b) Invoice 1-Apr ₹1,00,000 + ₹18,000 GST; only ₹59,000 paid by day 180 → reverse ITC proportionate to unpaid half = ₹9,000 + interest.
- (c) Ageing of creditors with ITC-taken flag.
- (d) Reverse in the return for the tax period right after the 180 days; re-avail when paid; s.16(4) time limit does not apply to re-availing [S2 read]. Entry: Dr ITC reversal receivable/Expense ₹9,000, Cr Input GST ₹9,000; interest to P&L [GK for entry].
- (e) s.16(2) second and third provisos (wording substituted w.e.f. 1 Oct 2023) [S3 read]; Rule 37 (reversal proportionate to unpaid amount; supplies under RCM excluded) [S2 read]. Constitutional challenge pending in Gujarat HC (Priya Blue Industries) — rule stands for now [S5 read].
- (f) **Yes.** Data: invoice dates, payments allocated bill-wise (see A9), ITC ledger.
- (g) [S2 read], [S3 read], [S5 read].

### B10. ITC time limit s.16(4)
- (a) ITC on an invoice/debit note cannot be taken after 30 November following the FY end, or after filing the annual return, whichever is earlier [S3 read].
- (b) FY 2025-26 invoice found in Dec 2026 → ITC lapsed (if not taken by 30 Nov 2026).
- (c) Old unclaimed invoices in PR.
- (d) Charge GST to cost: Dr Expense, Cr Input GST [GK].
- (e) s.16(4) [S3 read].
- (f) **Yes.** Date logic.
- (g) [S3 read].

### B11. Credit notes and post-sale discounts
- (a) Credit note issued late, or supplier reduces tax but recipient keeps ITC.
- (b) Supplier issues CN for ₹10,000 + ₹1,800 GST in Dec 2026 for a FY 2025-26 sale → past the 30 Nov 2026 limit; supplier cannot reduce output tax.
- (c) Check CN dates against s.34(2) limit; check recipient ITC reversal.
- (d) Recipient: Dr Supplier ₹11,800, Cr Purchases ₹10,000, Cr Input GST ₹1,800 [GK].
- (e) s.34 (see A6, A7) [S4 read].
- (f) **Yes.**
- (g) [S4 read].

### B12. E-invoice (IRN) and e-way bill issues
- (a) Business above threshold issues invoice without IRN, or reports late; IRN data, e-way bill and GSTR-1 don't agree.
- (b) AATO ₹12 crore; invoice dated 1-May reported to IRP on 15-June → beyond 30-day window.
- (c) Compare sales register with IRN list and e-way bills.
- (d) Generate IRN in time; correct GSTR-1.
- (e) E-invoice threshold ₹5 crore (from 1 Aug 2023); 30-day reporting limit for AATO ≥ ₹10 crore from 1 Apr 2025 (GSTN advisory) [S31 snippet — U, check notification]. E-invoice data auto-fills GSTR-1 and e-way bill [S31 snippet].
- (f) **Yes.** Data: AATO, IRN register.
- (g) [S31 snippet].

### B13. Fake invoices, bogus suppliers, circular trading
- See H2.

---

## C. Income-tax-linked problems

### C1. Late payment to micro/small enterprise (old s.43B(h); new s.37(2)(g))
- (a) Expense payable to a micro or small enterprise not paid within the time in s.15 of MSMED Act (not exceeding 45 days) is deductible only when actually paid [S10 read].
- (b) Purchase ₹3,00,000 on 1-Mar-2026 from a micro enterprise (written agreement 45 days); unpaid at 31-Mar and paid 30-Apr (after 45 days, i.e., after 15-Apr) → ₹3,00,000 disallowed for FY 2025-26, allowed in the year paid.
- (c) List MSE creditors (Udyam), compute due date per agreement (15 days if no written agreement / up to 45 days with agreement [S41 snippet]), compare payment dates.
- (d) No book entry; tax computation adjustment and tax audit reporting [snippet].
- (e) s.43B(h) of 1961 Act = s.37(2)(g) of 2025 Act (Rajya Sabha reply 21 Jul 2026) [S10 read]. Medium enterprises are outside (micro and small only) [S10 read; S41 snippet]. Treatment of traders: **U** — not confirmed in sources read.
- (f) **Yes.** Data: vendor MSME status & category, agreement terms, bill-wise payment allocation.
- (g) [S10 read], [S41 snippet].

### C2. TDS not deducted / wrong section / wrong rate
- (a) Payment to contractor/professional/seller without TDS, or under wrong section.
- (b) 194Q example from secondary source: purchases ₹90 lakh from one seller → TDS 0.1% on ₹40 lakh above ₹50 lakh = ₹4,000; buyer's previous-year turnover > ₹10 crore; seller-wise threshold; 5% if no PAN [S38 snippet — U].
- (c) Compare payments by party and nature with TDS rules and cumulative thresholds.
- (d) Deduct & deposit with interest; file correction [GK].
- (e) From 1 Apr 2026: s.393(1) table — contractors Sl. 6(i) (old 194C), professional/technical fees Sl. 6(iii) (old 194J), rent Sl. 2(ii) (old 194I), commission Sl. 1(ii) (old 194H), purchase of goods within Sl. 8 (old 194Q; sub-item inferred) [S8 read]. Rates/thresholds not confirmed in sources read — **do not hard-code without checking**.
- (f) **Yes (rule-based).** Needs an up-to-date rate/threshold table keyed by date.
- (g) [S8 read], [S38 snippet].

### C3. Books vs Form 26AS / AIS
- (a) Income/TDS in books differs from what the department sees.
- (b) Books: TDS receivable ₹12,000; 26AS shows ₹10,000 (one customer didn't file).
- (c) Steps: download 26AS, collect Form 16A, check bank receipts vs invoices net of TDS, confirm books, reconcile [S9 read]. Timing: TDS deducted in March, income recognised next year is a common AIS mismatch [S40 snippet].
- (d) Correct own books, or get deductor to correct [S9 read]; AIS feedback [S40 snippet].
- (e) TDS credit rules; procedures [S9].
- (f) **Yes.** Data: 26AS/AIS export (JSON/PDF), TDS receivable ledger.
- (g) [S9 read], [S40 snippet].

### C4. Employee PF/ESI contribution deposited late
- (a) Employee's share deducted from salary but deposited after the statutory due date → deduction lost permanently.
- (b) June PF employee share ₹24,000 deposited 25-July (late) → ₹24,000 disallowed.
- (c) Compare challan dates with due dates under the PF/ESI laws.
- (d) Tax computation disallowance; pay on time going forward.
- (e) Supreme Court, Checkmate Services (12 Oct 2022): employee contributions deductible only if deposited by the due date under the relevant fund law; s.43B does not save it [S19 read; S46 snippet]. Exact PF/ESI due dates (e.g., 15th) **not confirmed** in sources read [U].
- (f) **Yes.** Payroll + challan data.
- (g) [S19 read], [S46 snippet].

### C5. Cash payments/receipts beyond limits
- (a) Business expense paid in cash above ₹10,000 to one person in a day is disallowed (s.40A(3), Rule 6DD exceptions); receiving ₹2 lakh or more in cash in a day/transaction/event is prohibited (s.269ST) [S39 snippet]. New 2025 Act equivalents **not confirmed** [U].
- (b) Cash paid ₹15,000 to a transporter in one day.
- (c) Scan cash book by party/day totals.
- (d) Tax computation disallowance; change payment mode.
- (e) as above [S39 snippet].
- (f) **Yes.**
- (g) [S39 snippet].

---

## D. Bank reconciliation

General: reasons for difference are timing differences and errors in cash book or pass book; regular BRS is an internal control that discourages embezzlement (e.g., cashier enters deposit in cash book but never deposits) [S12 read].

### D1. Cheques issued but not presented
- (a) Cheque recorded in cash book at issue; bank debits only when presented [S12 read].
- (b) Cheque ₹25,000 to supplier on 31-Mar, presented 5-Apr [S12 read pattern].
- (c) Unmatched cash-book credits.
- (d) No entry; reconciling item. Very old unpresented cheques: investigate / write back [GK].
- (e) BRS practice [S12].
- (f) **Yes.** Match by cheque number/amount; ageing of unpresented items.
- (g) [S12 read], [S13 read].

### D2. Cheques deposited but not credited
- (a) Deposit recorded in books; bank credits later (e.g., holidays) — ICAI example ₹30,000 deposited 30-Mar credited 2-Apr [S12 read].
- (c)-(d) Reconciling item; follow up if long delay ("undue delay in clearance... shown up by reconciliation") [S12].
- (f) **Yes.**
- (g) [S12 read].

### D3. Bank charges, interest, direct debits/credits not in books
- (a) Bank charges, interest charged/credited, standing-instruction payments, dividends collected [S12 read, S13 read].
- (b) Statement shows charges ₹590 (₹500 + ₹90 GST) and interest credit ₹1,240.
- (c) Unmatched bank lines.
- (d) Dr Bank charges ₹500, Dr Input GST ₹90 [U — ITC eligibility depends on bank's GST invoice], Cr Bank ₹590; Dr Bank ₹1,240, Cr Interest income ₹1,240 [GK].
- (f) **Yes** — easy wins for the agent; rules on narration ("CHGS", "INT").
- (g) [S12 read], [S13 read].

### D4. Direct deposits by customers / unidentified receipts
- (a) Customers pay directly without telling us; bank credits stay unmatched in books [S12 read].
- (b) NEFT ₹47,200 with narration "NEFT/AXIS/RAMESH K".
- (c) Match amount to open invoices; party names in narration; UTR.
- (d) Dr Bank, Cr Customer (when identified); else Cr Suspense/"Unidentified receipts" pending inquiry [GK].
- (f) **Partly.** Agent suggests candidate invoices with confidence; human confirms.
- (g) [S12 read].

### D5. Dishonoured cheques / bills
- (a) Bank debits back a bounced cheque or a dishonoured discounted bill plus charges; firm learns from statement [S12 read, S13 read].
- (d) Dr Customer (amount + charges), Cr Bank [GK].
- (f) **Yes.**
- (g) [S12 read], [S13 read].

### D6. Errors in cash book or by bank
- (a) Wrong amount, wrong totals, omitted entries; bank wrongly debiting/crediting [S12, S13]. NCERT example: ₹5,000 cheque recorded as ₹500 [search snippet].
- (d) Correct own errors by entry; ask bank to correct its errors [GK].
- (f) **Yes.**
- (g) [S12 read], [S13 read].

### D7. Duplicate entries
- (a) Same transaction recorded twice (e.g., statement imported twice, manual + feed) [S13 read lists duplicated entries].
- (c) Same UTR/date/amount twice.
- (d) Delete/reverse duplicate.
- (f) **Yes.** Use UTR/transaction ID as unique key.
- (g) [S13 read].

### D8. UPI / payment-gateway settlements
- (a) Gateway references rarely match bank narration; gateway bundles many payments into one transfer and deducts fees; money arrives T+1/T+2 [S26 read].
- (b) 37 UPI/card sales total ₹48,500 on 10-Dec; bank credit 11-Dec ₹48,212 (₹288 fees incl. GST).
- (c) Clearing-account approach; weekly check that clearing balance is near zero [S26 read].
- (d) Dr Gateway clearing (sales receipts); on settlement Dr Bank ₹48,212, Dr Gateway charges ₹244, Dr Input GST ₹44, Cr Gateway clearing ₹48,500 [GK; S26 says gateway fees as expense and GST on MDR claimable].
- (e) S26 states UPI P2M carries zero MDR under RBI guidelines and card/wallet MDR attracts 18% GST [S26 read — vendor blog, U].
- (f) **Partly.** Needs gateway settlement reports; split-matching one bank line to many invoices.
- (g) [S26 read].

---

## E. Errors and rectification

ICAI classification [S11 read]: **Errors of principle** (e.g., furniture purchase debited to Purchases — trial balance still tallies); **clerical errors**: **omission** (complete omission — TB tallies; partial omission — TB does not tally), **commission** (wrong totalling, wrong-side posting — TB does not agree), **compensating** (excess debit cancels excess credit — TB agrees). For rectification: **Type 1** = mistake in one account only (casting, one-side posting) → before TB: correct the ledger directly; after TB: journal entry via **Suspense A/c**. **Type 2** = mistake in both accounts (principle, compensating, complete omission) → journal entry, no suspense. Errors found **in the next year**: nominal (P&L) items go through **Profit and Loss Adjustment A/c** (treated as prior-period items) [S11 read].

### E1. Error of omission
- (b) Purchase of furniture ₹40,000 on credit not recorded at all (TB agrees).
- (c) Missing document in register (document sequence gaps), party statement, GSTR-2B "only in 2B".
- (d) Dr Furniture ₹40,000, Cr Supplier ₹40,000 [GK].
- (f) **Partly** — only if a source document exists elsewhere (2B, bank, email).
- (g) [S11 read].

### E2. Error of commission
- (b) Sales book under-cast by ₹1,000 (TB disagrees); or ₹5,000 paid to Ramesh debited to Suresh.
- (d) Under-casting found after TB: Dr Suspense ₹1,000, Cr Sales ₹1,000. Wrong party: Dr Ramesh, Cr Suresh [S11 read method; amounts mine].
- (f) **Yes** — totals recomputation, party GSTIN check.
- (g) [S11 read].

### E3. Error of principle (capital vs revenue etc.)
- (b) Machine ₹2,00,000 debited to Purchases.
- (d) Dr Machinery ₹2,00,000, Cr Purchases ₹2,00,000 (ICAI gives "Furniture A/c Dr To Purchases A/c") [S11 read]. Then depreciation.
- (e) AS 10 recognition criteria (see F3) [S15 read].
- (f) **Partly** — LLM can read item description ("CNC machine", "laptop") and flag; needs capitalisation policy.
- (g) [S11 read], [S15 read].

### E4. Compensating errors
- (b) Sales over-cast ₹500 and purchases over-cast ₹500 → TB agrees; profit unaffected but both heads wrong.
- (c) Hard — analytical review, re-adding books.
- (d) Dr Sales ₹500, Cr Purchases ₹500 [GK].
- (f) **Hard.** Only by independent recomputation from source documents (our pipeline can recompute from documents — an advantage).
- (g) [S11 read].

### E5. Transposition and slide errors
- (b) ₹5,640 entered as ₹4,650 → difference ₹990 = 9 × 110.
- (c) Difference divisible by 9 test [GK]; compare with source.
- (f) **Yes.**
- (g) [S6 read for transposition example].

### E6. Suspense account and rectification in the next year
- (b) TB short on credit side by ₹1,000 → Suspense Cr ₹1,000 until found.
- (d) After finding, entries clear suspense to nil; prior-year nominal errors via P&L Adjustment A/c [S11 read].
- (e) Material prior-period items disclosed separately (AS 5) — see F7.
- (f) **Yes** — agent should refuse to "plug" with suspense without an open-items list.
- (g) [S11 read].

---

## F. Year-end and valuation

### F1. Inventory at lower of cost and NRV; obsolete stock
- (a) Stock must be at lower of cost and NRV; cost excludes abnormal wastage, storage, unrelated admin overheads and selling costs; LIFO not allowed (FIFO, weighted average, specific identification) [S23 read]. Raw materials are not written down if finished goods will sell at or above cost; if material price falls and finished goods cost exceeds NRV, write down — replacement cost may be best NRV [S23 read; ICAI EAC snippet]. Item-by-item generally; groups in some cases [snippet — U].
- (b) 100 old-model inverters cost ₹8,000 each; can now sell for ₹6,500 less ₹300 selling cost → NRV ₹6,200 → write-down ₹1,80,000.
- (c) Stock ageing, last sale price, slow-moving list, post-year-end sales.
- (d) Closing stock valued at ₹6,20,000 instead of ₹8,00,000 (or Dr Loss on inventory write-down, Cr Inventory) [GK].
- (e) AS 2 [S23 read].
- (f) **Partly.** Needs item-wise cost and recent selling prices; obsolescence judgement needs human.
- (g) [S23 read].

### F2. Depreciation errors; change in useful life/method
- (a) Wrong rate, wrong date of use, no component split; changes in residual value/useful life/method treated wrongly.
- (b) Machine ₹10,00,000, life changed from 15 to 10 years after 3 years → remaining carrying amount spread over remaining 7 years (prospective).
- (c) Fixed asset register recomputation.
- (d) Adjust current and future depreciation only — **change in accounting estimate, prospective, past not restated** [S15 read].
- (e) AS 10 paras 50-53: review residual value, useful life, method at each balance-sheet date; component accounting; Schedule II (companies) indicative lives; residual value not more than 5% unless justified [S15 read]. Income-tax depreciation is separate [GK].
- (f) **Yes.**
- (g) [S15 read].

### F3. Capital vs revenue expenditure
- (a) Repairs vs improvements.
- (b) ₹1,50,000 overhaul that extends machine life by 5 years vs ₹15,000 routine servicing.
- (c) Description and effect test: "does this enhance future benefits compared to original performance? Yes → capitalise; No → expense" [S15 read].
- (d) Capitalise: Dr Machinery, Cr Repairs (if wrongly expensed) [GK].
- (e) AS 10 paras 12-14 [S15 read].
- (f) **Partly** — LLM can classify from invoice text but needs human sign-off and a materiality threshold.
- (g) [S15 read].

### F4. Revaluation of fixed assets (AS 10)
- (a) Revaluation model is an optional policy applied to an entire class of PPE; increase → revaluation reserve (unless reversing earlier P&L decrease); decrease → P&L, except to the extent of earlier surplus for the same asset [S15 read; S42 snippet]. Revalue often enough that carrying amount is not materially different from fair value [S15 read].
- (b) Land cost ₹20 lakh revalued to ₹30 lakh → Dr Land ₹10 lakh, Cr Revaluation Reserve ₹10 lakh. Next revaluation ₹26 lakh → Dr Revaluation Reserve ₹4 lakh, Cr Land ₹4 lakh.
- (c) Valuer reports; check whole class revalued.
- (e) AS 10 paras 34-44 [S15 read]. Ind AS 16 revaluation model is similar in idea (surplus in OCI) [GK — not verified here, U].
- (f) **Partly** — arithmetic yes; fair value needs valuer.
- (g) [S15 read], [S42 snippet].

### F5. Impairment (AS 28)
- (a) At each balance-sheet date look for indications (fall in market value, adverse environment, obsolescence/damage, worse performance etc.); if present, compare carrying amount with **recoverable amount = higher of net selling price and value in use**; loss to P&L (or to revaluation surplus for revalued assets) [S17 read]. AS 28 not mandatory for micro enterprises; SMCs/SMEs may estimate value in use without discounting [S17 read].
- (b) Plant carrying ₹60 lakh; NSP ₹45 lakh; VIU ₹50 lakh → loss ₹10 lakh [S43 snippet example].
- (d) Dr Impairment loss ₹10 lakh, Cr Plant (or Accumulated impairment) ₹10 lakh [GK].
- (f) **Partly** — agent can check indicators (idle asset, falling sales), but estimates need human.
- (g) [S17 read], [S43 snippet].

### F6. Provisions and contingent liabilities (AS 29)
- (a) Provision only if present obligation from past event + probable outflow + reliable estimate (para 14); otherwise disclose contingent liability unless remote; contingent assets not recognised; measure at best estimate, generally no discounting; review each balance-sheet date [S16 read]. Small entities exempt from some detailed disclosures (paras 66, 67) [S16 read].
- (b) Warranty: 1,000 units × 3% claim rate × ₹2,000 = ₹60,000 provision (illustration from search summary) [S16 read for warranty class approach]. GST demand notice ₹5 lakh being contested, lawyer says outflow not probable → disclose only.
- (d) Dr Warranty expense ₹60,000, Cr Provision for warranty ₹60,000 [GK].
- (f) **Partly** — agent can collect legal notices/warranty history; probability needs human.
- (g) [S16 read].

### F7. Prior-period items (AS 5)
- (a) Income/expense in current period arising from errors or omissions in earlier periods; disclose nature and amount separately in P&L (para 15); materiality judged by volume, nature and impact — a fixed rupee cut-off alone is not valid [S18 read]. Changes in estimates are **not** prior-period items [snippet]. Ind AS 8 instead requires retrospective restatement of material errors [snippet — U].
- (b) Electricity bill of March 2025 ₹45,000 missed in FY 2024-25, booked in FY 2025-26 → prior-period item.
- (c) Entries in current year with document dates in earlier years.
- (d) Dr Prior-period expense ₹45,000, Cr Creditor/Bank [GK].
- (f) **Yes.** Date comparison of document vs posting period.
- (g) [S18 read].

### F8. Events after the balance-sheet date (AS 4)
- (a) Adjusting events give evidence about conditions at balance-sheet date (e.g., customer insolvency after year end confirming loss on receivable); non-adjusting (e.g., fall in investment value after year end) are not adjusted; dividends declared after year end not a liability (disclose); going-concern doubts → adjust [S14 read].
- (b) Debtor ₹2,00,000 at 31-Mar; declared insolvent 20-May before accounts approved → provide/write off.
- (c) Review post-year-end receipts, legal news, board minutes until approval date.
- (d) Dr Bad debts / Provision expense ₹2,00,000, Cr Debtor / Provision [GK].
- (f) **Partly.** Agent can scan post-year-end bank receipts and documents; needs approval date.
- (g) [S14 read].

### F9. Bad and doubtful debts
- (a) Receivables not collectible.
- (b) Debtor ₹80,000 overdue 400 days, no response.
- (c) Ageing, post-year-end receipts (AS 4 example) [S14 read].
- (d) Dr Bad debts ₹80,000, Cr Debtor; or provision for doubtful debts [GK]. GST relief on bad debts: **not researched** [U].
- (f) **Yes** for flagging; write-off decision is human.
- (g) [S14 read].

---

## G. Cut-off, accruals and other areas

### G1. Cut-off errors (sales and purchases); goods received not invoiced
- (a) Sales recorded in wrong year; goods received before year end without invoice not recorded.
- (b) Goods ₹1,00,000 received 29-Mar, invoice arrives 8-Apr → accrue at 31-Mar.
- (c) Record last GRN and dispatch numbers before year end; trace dispatches and receipts near year end; check post-year-end credit notes for pre-year-end sales [S33 snippet].
- (d) Dr Purchases ₹1,00,000, Cr GRNI accrual ₹1,00,000 [S33 snippet]; ITC only when invoice received and conditions met [S3].
- (e) Accrual concept; audit cut-off testing [S33 snippet].
- (f) **Yes.** Data: GRN/dispatch logs with dates, e-way bills, invoices.
- (g) [S33 snippet], [S3 read].

### G2. Accruals and prepaid expenses
- (a) Expenses for the year unpaid/unbilled (rent, salary, audit fee, interest) or paid in advance (insurance).
- (b) Annual insurance ₹12,000 paid 1-Jan → prepaid ₹9,000 at 31-Mar.
- (c) Compare 12-month pattern of recurring expenses; missing months flag accruals [GK].
- (d) Dr Prepaid ₹9,000, Cr Insurance ₹9,000 [GK].
- (f) **Yes.** Our pipeline already does accruals/prepaid — add "missing recurring month" detector.
- (g) [GK — no specific source read].

### G3. Branch / inter-company reconciliation
- (a) HO and branch accounts don't agree due to goods in transit, cash in transit, expenses paid by one for the other, errors [S35 snippet].
- (b) HO sent goods ₹50,000 on 30-Mar; branch receives 2-Apr.
- (c) Prepare reconciliation schedule before combining accounts [S35 snippet].
- (d) Post adjustment only in the books where the entry is missing: branch Dr Goods in transit ₹50,000, Cr HO; cash in transit: HO Dr Cash in transit, Cr Branch [S35 snippet].
- (f) **Yes.** Data: both ledgers.
- (g) [S35 snippet].

### G4. Petty cash
- (a) Cash plus vouchers should equal the fixed imprest amount; risks: missing vouchers, late replenishment, unreconciled funds, misappropriation [S34 snippet].
- (b) Imprest ₹10,000; count shows cash ₹3,200 and vouchers ₹6,300 → ₹500 shortage.
- (c) Surprise counts by someone other than custodian; pre-numbered vouchers; separate custody from record-keeping [S34 snippet].
- (d) Dr Cash shortage/Recoverable from custodian ₹500, Cr Petty cash ₹500 [GK].
- (e) Internal control; also cash limits (C5).
- (f) **Partly** — voucher gaps, round amounts, frequency anomalies; physical count is human.
- (g) [S34 snippet].

### G5. Payroll / PF / ESI
- See C4. Also TDS on salary, PF wage ceiling etc. — **not researched in this session** [U].

### G6. Related-party transactions
- (a) Transactions with KMP, relatives, and enterprises they significantly influence must be identified and disclosed (AS 18) [S36 snippet]. Ind AS 24 is wider [snippet].
- (b) Rent ₹30,000/month paid to proprietor's spouse.
- (c) Compare party PAN/address/bank account with list of related persons.
- (d) Disclosure; arm's-length review [GK].
- (e) AS 18; small-entity disclosure relief **not confirmed** [U].
- (f) **Partly** — needs related-party master list.
- (g) [S36 snippet].

### G7. MSME dues and payables ageing (Schedule III)
- (a) Companies must show trade payables ageing (<1, 1-2, 2-3, >3 years) split MSME / Others / Disputed MSME / Disputed Others; unbilled dues separately; ageing from due date or transaction date if no due date [S32 snippet]. MSME Form I (2024 amendment) asks for amount due and reason for delay [S32 snippet].
- (b) ₹4,00,000 due to a small enterprise for 70 days.
- (c) Vendor MSME flag + bill-wise ageing.
- (f) **Yes.**
- (g) [S32 snippet].

---

## H. Fraud red flags and controls

### H1. Duplicate payments and dirty vendor master
- (a) Same vendor exists twice; invoice re-keyed with changed number; credit note not applied so rebill looks new [S27 snippet].
- (b) ₹1,18,000 paid twice to "Om Electricals" and "OM ELECTRICALS PVT".
- (c) Fuzzy match on normalised invoice number + vendor + amount against full payment history; dedupe vendor master; validate bank details; restrict who edits vendors; three-way match (PO–GRN–invoice) [S27 snippet].
- (d) Recover from vendor: Dr Vendor (debit balance/receivable), Cr Bank on refund [GK].
- (f) **Yes.** One of the most automatable tests.
- (g) [S27 snippet].

### H2. Fake invoices, bogus suppliers, circular trading / round-tripping
- (a) Shell firms issue invoices without supply; recipients claim ITC; circular trading inflates turnover and creates e-way bills without goods movement; funds routed through many accounts and withdrawn quickly [S21 read].
- (b) New supplier registered 3 months ago bills ₹25 lakh of "services" to a goods trader; payment returned in cash via another party.
- (c) Red flags: non-operational firms with dummy directors, very large turnover within months, misuse of identity, e-way bills without movement, circular flows; tax department uses e-invoicing, analytics, IP-address correlation [S21 read]. Business side: check GSTIN status/age, GRN existence, transport proof, payment trail [GK].
- (d) Reverse ITC; s.17(5)(i) blocks ITC on tax paid under ss.74/129/130 [S7 read].
- (e) Scale: FY21–FY25 about ₹1.79 lakh crore fake ITC detected (press figures) [S21 read].
- (f) **Partly.** Agent can score risk (new GSTIN, mismatch of goods vs services, no GRN, round amounts) — cannot prove fraud.
- (g) [S21 read], [S7 read].

### H3. Unusual journal entries / management override (SA 240 / ISA 240)
- (a) Fictitious or late entries to manipulate results.
- (b) Manual JE on 31-Mar 23:50: Dr Debtors ₹5,00,000, Cr Sales ₹5,00,000 narration "adj".
- (c) Red flags: entries to unusual/seldom-used accounts, by people who don't normally post, at period end or post-closing with little explanation, round numbers, outside normal process [S28 snippet]. Management override is always a significant risk [S28 snippet]. Research: LLMs outperformed rule-based journal entry tests and classical ML on ledger anomaly detection and give explanations (AuditCopilot, arXiv 2512.02726) [S20 read].
- (d) Investigate; reverse unsupported entries.
- (e) SA 240 (Indian equivalent of ISA 240); ISA 240 revised Sept 2025 [S50 snippet]. Indian SA text not read [U].
- (f) **Yes** — strong case for an agent: score every JE.
- (g) [S20 read], [S28 snippet], [S50 snippet].

### H4. Maker-checker and segregation of duties
- (a) In small firms one person often records, pays and reconciles.
- (b) Accountant creates vendor, books invoice and releases payment ₹2,00,000 alone.
- (c) User-role and audit-trail review; separate custody from record keeping [S34 snippet]; restrict vendor-master edits [S27 snippet]; regular BRS as a control [S12 read].
- (d) Introduce approval step: maker posts, checker approves above a limit.
- (f) **Yes** from logs. Our pipeline design should itself be maker (AI) – checker (human or second agent).
- (g) [S12 read], [S27 snippet], [S34 snippet].

---

## What this means for building agents (short)

1. **Reconciliation agents give the biggest payoff:** party ledger vs statement (A1–A9), purchase register vs GSTR-2B/IMS (B1–B5), bank (D1–D8), books vs 26AS (C3). All need fuzzy matching (normalised invoice number, amount tolerance, date window) and an "exceptions register" with reason codes [S25 read].
2. **Date-driven rule engines:** 180-day ITC (B9), s.16(4) (B10), s.34 credit-note limit (B11), MSE 15/45 days (C1), PF/ESI due dates (C4), and Income-tax Act 1961 vs 2025 section mapping by date (C2). These need bill-wise payment allocation (A9) to work.
3. **Judgement items need human-in-the-loop:** capital vs revenue (F3), obsolescence (F1), provisions (F6), impairment (F5), related parties (G6), fraud risk (H2).
4. **Test-case design:** each problem above can become a seeded error in the mini test pack (e.g., duplicate invoice, wrong GSTIN, IGST/CGST swap, unpaid MSE bill on day 50, credit note only in supplier books, unpresented cheque, bank charges missing, transposed amount, capital item booked as purchase, blocked-credit catering bill).

---

## Sources

**Read (opened and read):**
- [S1] CBIC — CGST Rule 36: https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/rules/cgst_rules/active/chapter5/rule36_v1.00.html
- [S2] CBIC — CGST Rule 37: https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/rules/cgst_rules/active/chapter5/rule37_v1.00.html
- [S3] CBIC — CGST Act section 16: https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/acts/2017_CGST_act/active/chapter5/section16_v1.00.html
- [S4] CBIC — CGST Act section 34: https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/acts/2017_CGST_act/active/chapter7/section34_v1.00.html
- [S5] Grant Thornton Bharat — 180-day ITC reversal: https://www.grantthornton.in/en/insights/articles/whats-changing-with-the-180-day-itc-reversal-rule-under-gst/
- [S6] ACCA — Supplier statement reconciliations: https://www.accaglobal.com/in/en/student/exam-support-resources/foundation-level-study-resources/fa1/technical-articles/supplier-statement-reconciliations.html
- [S7] Taxmann — Section 17(5) blocked credits: https://www.taxmann.com/post/blog/section-175-of-cgst-act-2017-blocked-credits-under-gst/
- [S8] Taxmann — Section 393, Income-tax Act 2025 (TDS): https://www.taxmann.com/post/blog/section-393-income-tax-act-2025-tds
- [S9] Zoho Books Academy — TDS reconciliation: https://www.zoho.com/books/academy/in/taxes-and-compliance/tds-reconciliation.html
- [S10] TaxGuru — Finance Ministry clarifies s.43B(h) (Rajya Sabha reply, 21 Jul 2026): https://taxguru.in/income-tax/finance-ministry-clarifies-section-43bh-45-day-msme-payment-rule.html
- [S11] ICAI BoS — Rectification of Errors (Unit 6): https://live.icai.org/bos/vcc-2nd-batch-recorded-lectures/pdf/Unit 6_Rectification of errors.pdf
- [S12] ICAI BoS — Bank Reconciliation Statement: https://live.icai.org/bos/vcc/pdf/Bank_Reconcilation_Statement.pdf
- [S13] QuickBooks — Bank reconciliation process: https://quickbooks.intuit.com/global/resources/reports/bank-reconciliation-process/
- [S14] ICAI — AS 4: https://indasaccess.icai.org/Volume-III/AS/asb.html?a=107
- [S15] EIRC of ICAI — AS 10 (Revised 2016) training deck: https://www.eirc-icai.org/uploads/background_materials/AS 10_1777005077.pdf
- [S16] ICAI — AS 29: https://indasaccess.icai.org/Volume-III/AS/asb.html?a=130
- [S17] ICAI — AS 28: https://indasaccess.icai.org/Volume-III/AS/asb.html?a=129
- [S18] ICAI Expert Advisory Committee opinion on AS 5 prior-period items: https://eacopinion.icai.org/html/25/8.htm
- [S19] EY India — Supreme Court (Checkmate Services) on employees' PF/ESI: https://www.ey.com/en_in/technical/alerts-hub/2022/10/supreme-court-resolves-judicial-conflict-on-due-date-of-payment-of-employees-contributions
- [S20] arXiv — AuditCopilot: LLMs for fraud detection in double-entry bookkeeping: https://arxiv.org/abs/2512.02726v1
- [S21] Business Today — Shell firms, circular trading, fake GST invoices (Feb 2026): https://www.businesstoday.in/india/story/shell-firms-circular-trading-fake-gst-invoice-frauds-continue-despite-safeguards-515130-2026-02-08
- [S22] Taxmann — Audit procedures for external confirmations (SA 505): https://www.taxmann.com/post/blog/audit-procedures-for-external-confirmations/
- [S23] Studycaller — AS 2 summary: https://studycaller.com/standards/as/as-2-valuation-of-inventories
- [S24] GST Council / CBEC flyer — Reverse Charge Mechanism (2017, partly outdated): https://www.gstcouncil.gov.in/sites/default/files/e-version-gst-flyers/Reverse%20charge%20Mechanism.pdf
- [S25] ERPNext docs — Purchase reconciliation GSTR-2B mismatch: https://docs.frappe.io/erpnext/purchase-reconciliation-gstr-2b-mismatch
- [S26] Aaxonix — Zoho Books UPI payment reconciliation (vendor blog): https://aaxonix.com/resources/zoho-books-upi-payment-reconciliation-india/

**Seen only as search-result summaries (verify before relying):**
- [S27] Corpay — Duplicate payments: https://www.corpay.com/en-SG/resources/blog/duplicate-payment
- [S28] ICAEW — Management override: https://www.icaew.com/technical/audit-and-assurance/faculty-resources/implementing-isas/management-override
- [S29] IMS: Zoho FAQ https://www.zoho.com/in/books/academy/taxes-and-compliance/ims-in-gst.html ; ClearTax https://cleartax.in/s/faqs-on-invoice-management-system-ims-gst ; Tally https://tallysolutions.com/gst/ims-impact-on-gstr-2b-gstr-3b/
- [S30] Rule 88C (CBIC) https://taxinformation.cbic.gov.in/content/html/tax_repository/gst/rules/cgst_rules/active/chapter9/rule88c_v1.00.html ; Rule 88D (ClearTax) https://cleartax.in/s/rule-88d-cgst-itc-mismatch-gstr-2b-vs-gstr-3b ; GST portal https://tutorial.gst.gov.in/userguide/inputtaxcredit/Manual_comparison_of_liability_declared_and_ITC_claimed.htm
- [S31] E-invoice: GSTN advisory (Maharashtra GST copy) https://www.mahagst.gov.in/public/uploads/gstnadvisory/1760531580_293%20Advisory%20Time%20Limit%20for%20Reporting%20e%20Invoice%20on%20the%20IRP%20Portal%20%20Lowering%20of%20Threshold%20to%20AATO%2010%20Crores%20and%20Above.pdf ; ClearTax https://cleartax.in/s/time-limit-for-reporting-e-invoices-on-the-irp-portal
- [S32] KPMG — Schedule III amendments https://assets.kpmg.com/content/dam/kpmg/in/pdf/2021/05/chap-1-aau-schedule-III-to-the-companies-act-2013.pdf ; KPMG MSME Form I 2024 https://assets.kpmg.com/content/dam/kpmg/in/pdf/2024/08/firstnotes-mca-amends-order-regarding-information-about-payments-to-mse-suppliers.pdf
- [S33] OpenTuition FAU 13 substantive procedures (cut-off): https://opentuition.com/fia/fau/notes/fau-13-substantive-procedures/
- [S34] Washington State Auditor — Imprest/petty cash: https://sao.wa.gov/bars-annual-filing/bars-gaap-manual/accounting/expenditures/imprest-petty-cash-and-other-revolving-funds ; Rhode Island best practices https://controller.admin.ri.gov/sites/g/files/xkgbur621/files/2022-04/Best-Practices-for-Imprest-Cash-Funds%2012-01-17.pdf
- [S35] Branch accounting (exam material): https://open-exam-prep.com/study-guides/ph-cpa-licensure-exam/afar-liquidation-branch-combinations/afar-home-office-branch ; https://opentuition.com/topic/cash-in-transit-4/
- [S36] ICAI — AS 18: https://indasaccess.icai.org/Volume-III/AS/asb.html?a=119
- [S37] ICAI — AS 11: https://indasaccess.icai.org/Volume-III/AS/asb.html?a=112
- [S38] Income Tax Dept — TDS on purchase of goods: https://www.incometaxindia.gov.in/w/tds-on-purchase-of-goods ; Taxmann 194Q https://www.taxmann.com/post/blog/section-194q-deduction-of-tax-at-source-on-payment-for-purchase-of-goods
- [S39] Income Tax Dept — Limit on cash transactions: https://www.incometaxindia.gov.in/w/prohibited-transaction-in-cash/limit-on-cash-transactions%E2%80%8B ; ClearTax 40A(3) https://cleartax.in/s/section-40a3-of-income-tax-act
- [S40] 26AS reconciliation: CAclubindia https://www.caclubindia.com/articles/reconciliation-of-tds-with-form-26as-causes-of-mismatch-and-remedies-available-to-the-taxpayer-under-the-incometax-act-55897.asp ; Deloitte https://deloitte.com/content/dam/Deloitte/in/Documents/tax/in-tax-form-26-AS-reco-noexp.pdf
- [S41] 43B(h): Tally https://tallysolutions.com/accounting/section-43b-h-msme-payment-rules-compliance/ ; Taxmann FAQ https://taxmann.com/post/blog/faqs-understanding-section-43b-h-of-the-income-tax-act
- [S42] ICAI EAC on revaluation (old AS 10): https://eacopinion.icai.org/html/20/46.htm
- [S43] Studycaller — AS 28 example: https://studycaller.com/standards/as/as-28-impairment-of-assets
- [S44] Patron Accounting — Vendor reconciliation guide: https://www.patronaccounting.com/blog/vendor-reconciliation-guide
- [S45] Tally — GSTR-2B mismatches (page blocked when fetched): https://tallysolutions.com/gst/gstr-2b-reconciliation-mismatches-how-to-fix/
- [S46] Supreme Court — Checkmate Services judgment (12 Oct 2022): https://api.sci.gov.in/supremecourt/2015/3538/3538_2015_1_1501_38928_Judgement_12-Oct-2022.pdf
- [S47] RCM commentary: https://www.taxmann.com/post/blog/rcm-in-gst ; https://cleartax.in/s/reverse-charge-gst
- [S48] Taxscan — post-sale discount provisions from 1 Nov 2026: https://www.taxscan.in/gst/most-important-new-provisions-relating-to-post-sale-discounts-credit-notes-and-refunds-applicable-from-1st-november-govt-notifies
- [S49] arXiv — LLM anomaly detection papers: https://arxiv.org/abs/2406.03614 ; https://arxiv.org/pdf/2610.06133
- [S50] ISA 240 (Revised, Sept 2025) via MIA: https://mia.org.my/storage/2025/10/ISA-240-Revised.pdf

## Gaps / not researched (to do)
- Exact PF/ESI due dates; TDS rates and thresholds under s.393; GST on advances; place-of-supply rules; GST relief on bad debts; Ind AS 16/21/37 details; AS 18 small-entity relief; current effective status of Rule 88C/88D; s.40A(3)/269ST numbering under the 2025 Act.
