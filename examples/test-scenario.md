# Test Scenario: PawCare Veterinary Network

## How to use this file

This file has two parts.

- **Part A — Initial Brief:** paste this into your agent at Stage 1 (System Intake).
- **Part B — Client Knowledge Base:** these are the "hidden" details of the client. Use them to answer your agent's interview questions in Stage 2. You can answer manually using this file, or give Part B to another LLM as a system prompt and let it play the client. If your agent asks something not covered in Part B, answer with something reasonable and consistent with the rest.

---

## Part A — Initial Brief

Hello, I run PawCare, a network of veterinary clinics in a mid-sized city. We currently manage everything with spreadsheets and paper files, and it has become a mess. We want a proper database for the whole network.

We have several branches. Each branch has a name, address, phone number and opening hours. Our staff includes veterinarians, nurses and receptionists. Veterinarians have a license number and one or more specialties (for example surgery, dentistry, dermatology), and some of them work in more than one branch on different days.

Our customers are pet owners. We keep their contact details and we also keep records of their pets: name, species, breed, date of birth, sex, microchip number if there is one, and any known allergies. A pet can belong to more than one owner, for example a family, and an owner can have many pets.

The main activity is appointments. A pet owner books an appointment for a pet with a specific veterinarian at a specific branch for a specific time slot. Appointments can be cancelled or rescheduled, and we want to remember the history of that. After an appointment takes place, the veterinarian writes a medical record: complaints, diagnosis, treatments performed, and possibly a prescription. Sometimes lab tests are ordered, and the results come back later.

We sell and use medicines and supplies, and we need to know how much stock each branch has. Medicines come in batches with expiry dates, and we must never use or sell an expired batch.

We also bill the owners. Each visit produces an invoice with several line items (consultation, procedures, medicines, products). Payments can be made in several installments and by different methods.

Finally, we want to send vaccination reminders to owners when a pet's next vaccine is due, and to get monthly reports on revenue, busiest veterinarians, and most-used medicines per branch.

Please design the database for us.

---

## Part B — Client Knowledge Base (answers to interview questions)

### Organization and scale
- Currently **6 branches**, planning to reach about **12 within 3 years**.
- About **45 veterinarians**, **60 nurses**, **20 receptionists** today.
- About **90,000 pet owners** and **130,000 pets** in the records; growing about 15% per year.
- Around **1,200 appointments per day** across the network on average, with peaks of about 2,000 on Saturdays and during spring.
- Records must be kept for **at least 10 years**; nothing medical is ever physically deleted (only marked inactive/archived).
- The system will run on **one Linux server managed by a single sysadmin**; the budget is small, so we prefer free/open-source software and simple deployment. No cloud requirement.

### Staff
- Each staff member has: full name, national ID, phone, email, hire date, salary, and a role (veterinarian, nurse, receptionist, manager). Each staff member is assigned to at least one branch.
- Veterinarians additionally have a **unique license number**, and a set of **specialties** (a vet may have several; a specialty is shared by many vets). Each vet has a "years of experience" value.
- Vets work in a branch on specific **weekdays and time ranges** (a weekly schedule). A vet can have a different schedule in each branch. Example: Dr. A works at Branch 1 on Sat/Sun/Mon 08:00–14:00 and at Branch 3 on Tue/Wed 14:00–20:00.
- Each branch has exactly one **branch manager**, who is a staff member working in that branch.
- Staff members who leave are not deleted; we record an end date.

### Owners and pets
- An owner has: full name, national ID (unique), one or more phone numbers (one marked primary), email (optional), address, preferred contact method (SMS/email/phone), and registration date.
- A pet has: name, species (dog, cat, bird, rabbit, reptile, etc.), breed (optional; breeds belong to a species), sex, birth date (may be approximate), color, weight history (we measure weight at visits), microchip number (unique when present), neutered status, and known allergies (can be several, free text with severity).
- Ownership: a pet may have **several owners at the same time**, one of whom is marked as the **primary owner** (responsible for payment). Ownership can change over time (pet sold or given away), and we want to keep **ownership history with start and end dates**.
- A pet can be marked **deceased** with a date.

### Appointments
- Each appointment has: pet, the owner who booked it, vet, branch, date, start time, duration (15/30/60 minutes), reason, and a status (**scheduled, confirmed, completed, cancelled, no-show**).
- **A vet cannot have two overlapping appointments**, and a vet can only be booked inside their working schedule at that branch. This is a critical rule because several receptionists may book at the same time.
- Appointments are booked by receptionists (and sometimes by owners through a future mobile app; ignore the app for now but note that owners may become system users later).
- **Reschedule and cancellation history:** when an appointment is rescheduled, we keep the old date/time, who changed it, when, and the reason. A cancelled appointment keeps a cancellation reason and who cancelled it (owner or clinic).
- Some appointments are **emergency walk-ins** with no prior booking; they are created at arrival with the same structure and are flagged as emergency.
- A pet cannot be booked for two appointments at the same time.

### Medical records
- Each completed appointment has **exactly one medical record**, written by the vet who did the visit (usually the booked vet, but sometimes a different vet covers; keep both the booked vet and the actual vet).
- A record contains: chief complaint, symptoms, diagnosis (one or more, chosen from a standard diagnosis list, with an optional free-text note), body temperature, weight at visit, treatment notes, follow-up recommendation (date if any).
- **Procedures:** a record can include multiple performed procedures (e.g., vaccination, X-ray, tooth cleaning, surgery). The procedure catalog has a name, category, and **standard price**. For each performed procedure we record the nurse(s) or vet(s) who assisted.
- **Vaccinations:** a vaccination is a special kind of procedure that also records the vaccine product, the batch used, and the date the **next dose is due**. The reminder system uses that due date.
- **Prescriptions:** a record can have a prescription with several lines; each line has the medicine, dose, frequency, duration in days, and instructions. A medicine can be a prescription-only or over-the-counter item.
- **Lab tests:** the vet can order lab tests during a visit. A test type has a name and a set of measured parameters, and **different test types have different parameters** (a blood count has dozens of parameters, a urine test has a few). Each result consists of parameter values, units, and the normal range; results arrive later and the order has a status (ordered, sample collected, result ready). Results must be linked back to the record.
- Attachments such as X-ray images and PDF reports are stored as **files on disk**; the database only stores their path, type, size, upload time, and who uploaded them.

### Inventory and products
- Items we stock: **medicines, vaccines, and retail products** (food, toys, accessories). Each item has a code (SKU), name, category, unit (box, bottle, piece), manufacturer, and a default selling price. Medicines also have an active ingredient and a flag for prescription-only.
- Stock is tracked **per branch and per batch**. A batch has a batch number, expiry date, purchase date, purchase price, and the supplier it came from. The same item can have many batches at the same branch.
- Quantity changes are recorded as **stock movements** (purchase received, sold, used in treatment, transferred between branches, discarded due to expiry, adjustment) with date, quantity, who did it, and the branch (for transfers: source and destination branch).
- The system must **never allow using or selling an expired batch**, and should use the earliest-expiring batch first (FEFO).
- Suppliers have a name, contact person, phone, email, and address. A supplier can supply many items; an item can come from many suppliers.
- When stock of an item in a branch falls below a **reorder level** (defined per item per branch), managers want a low-stock report.
- Stock must stay **consistent under concurrent use**: two nurses must not be able to take the last box at the same time.

### Billing and payments
- Each completed appointment produces **at most one invoice**. Retail purchases without an appointment also produce an invoice (walk-in sale), in which case there is no pet/appointment, but there is still a customer or an anonymous buyer.
- An invoice has: number (unique, sequential per branch per year), date, branch, the owner billed, status (**draft, issued, partially paid, paid, cancelled**), a discount (percentage or fixed), tax, and total.
- **Invoice lines** can be procedures, medicines/products, or other charges. Each line stores the **price at the time of sale** (prices change over time, and old invoices must never change), the quantity, and any line discount.
- **Price history:** we keep the history of the default price for procedures and items (with effective-from date).
- **Payments:** an invoice can be paid in several installments. A payment has a date, amount, method (cash, card, bank transfer, online), reference number (for card/transfer), and the staff member who received it. The sum of payments must not exceed the invoice total.
- Invoices that were issued can't be edited; corrections happen by cancelling and issuing a new one, and the link between them must be kept.
- Some owners have a **loyalty discount level** (none, silver, gold) that depends on their total spending in the past year.

### Reminders and notifications
- The system should generate **vaccination reminders** a configurable number of days before the due date, and **appointment reminders** one day before an appointment.
- A reminder has: the owner, the pet (if relevant), type, scheduled send date, channel (SMS/email), status (pending, sent, failed), and the time it was actually sent. The actual sending is done by another system; the database only has to store and expose the reminders.

### Reporting needs
- Monthly revenue per branch and per vet; revenue broken down by procedures, medicines, and products.
- Busiest vets and busiest time slots per branch.
- Most prescribed and most used medicines per branch.
- Vaccinations due in the next 30 days.
- Appointments statistics: cancellation rate, no-show rate.
- Stock expiring in the next 60 days.
- Reports run mostly at night or on request by managers; they may be slow-ish but should not exceed a few seconds for typical queries.

### Users, security and privacy
- System users are staff members. Roles and permissions: 
  - **Receptionist:** manage owners, pets, appointments, invoices and payments for their own branch.
  - **Nurse:** view appointments, record procedures and stock usage in their branch.
  - **Veterinarian:** everything about their own patients' medical records; read-only on other vets' records in the same branch.
  - **Branch manager:** all data of their branch including reports.
  - **Network admin:** everything.
- Owner personal data (phone, address, national ID) is sensitive; access should be restricted by role.
- We need an **audit trail** of changes to medical records and invoices (who changed what and when).
- Passwords and login details are managed by the application, but the database must store the user accounts, roles, and last login time.

### Other business rules
- National IDs, license numbers, microchip numbers, SKUs, and invoice numbers are unique.
- A branch's opening hours may differ per weekday, and a branch can have closed days (holidays) when no appointments can be booked.
- A vet's appointment duration is limited to the time left in their schedule slot.
- Weight values, prices, and quantities can never be negative; a pet's birth date cannot be in the future.
- A medical record can only be created for an appointment whose status is "completed".
- Deleting data is avoided in general; prefer status flags and end dates.
- Currency is a single currency; amounts have at most 2 decimal places. Dates and times are in the local time zone.

### Things the client is unsure about (the agent should detect and discuss these)
- Whether **boarding/hotel services** (pets staying overnight) will be added later. Not required now, but the design should not make it very hard to add.
- Whether an owner can have **multiple addresses**. (Answer if asked: yes, rarely; keep one primary address and allow others.)
- Whether branches will ever **share inventory** officially. (Answer if asked: transfers between branches already happen, as described above.)
- Whether **insurance companies** will pay part of an invoice in the future. (Answer if asked: maybe in a year; not required now.)
