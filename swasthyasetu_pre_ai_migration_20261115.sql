--
-- PostgreSQL database dump
--

\restrict FdChHeWluSmSUD94ohZea2rlv7A3SasP2JkHQaWthx1mR2Iofo5jh4MddkPJ87L

-- Dumped from database version 16.15
-- Dumped by pg_dump version 16.15

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: user_role; Type: TYPE; Schema: public; Owner: healthcare
--

CREATE TYPE public.user_role AS ENUM (
    'ADMIN',
    'ASHA',
    'DOCTOR',
    'PATIENT'
);


ALTER TYPE public.user_role OWNER TO healthcare;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: account_activation_tokens; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.account_activation_tokens (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    token_hash character varying(128) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone
);


ALTER TABLE public.account_activation_tokens OWNER TO healthcare;

--
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


ALTER TABLE public.alembic_version OWNER TO healthcare;

--
-- Name: appointment_reminders; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.appointment_reminders (
    id uuid NOT NULL,
    appointment_id uuid NOT NULL,
    reminder_key character varying(32) NOT NULL,
    due_at timestamp with time zone NOT NULL,
    status character varying(20) DEFAULT 'PENDING'::character varying NOT NULL,
    attempts integer DEFAULT 0 NOT NULL,
    next_attempt_at timestamp with time zone,
    sent_at timestamp with time zone,
    last_error text,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    scheduled_for timestamp with time zone NOT NULL
);


ALTER TABLE public.appointment_reminders OWNER TO healthcare;

--
-- Name: appointment_status_history; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.appointment_status_history (
    id uuid NOT NULL,
    appointment_id uuid NOT NULL,
    status character varying(30) NOT NULL,
    changed_by uuid NOT NULL,
    note character varying(500),
    changed_at timestamp with time zone NOT NULL
);


ALTER TABLE public.appointment_status_history OWNER TO healthcare;

--
-- Name: appointments; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.appointments (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    doctor_id uuid,
    scheduled_by uuid NOT NULL,
    scheduled_at timestamp with time zone NOT NULL,
    status character varying(30) NOT NULL,
    reason character varying(500),
    notes text,
    created_at timestamp with time zone NOT NULL,
    scheduled_end_at timestamp with time zone NOT NULL
);


ALTER TABLE public.appointments OWNER TO healthcare;

--
-- Name: asha_workers; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.asha_workers (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    worker_code character varying(50) NOT NULL,
    village character varying(150) NOT NULL,
    district character varying(150) NOT NULL,
    state character varying(100) NOT NULL
);


ALTER TABLE public.asha_workers OWNER TO healthcare;

--
-- Name: audit_logs; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.audit_logs (
    id uuid NOT NULL,
    actor_id uuid,
    action character varying(100) NOT NULL,
    resource_type character varying(100) NOT NULL,
    resource_id character varying(100),
    metadata_json json,
    created_at timestamp with time zone NOT NULL
);


ALTER TABLE public.audit_logs OWNER TO healthcare;

--
-- Name: consultations; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.consultations (
    id uuid NOT NULL,
    appointment_id uuid NOT NULL,
    patient_id uuid NOT NULL,
    doctor_id uuid NOT NULL,
    diagnosis text NOT NULL,
    treatment_plan text NOT NULL,
    notes text,
    finalized_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL
);


ALTER TABLE public.consultations OWNER TO healthcare;

--
-- Name: doctors; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.doctors (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    doctor_code character varying(50) NOT NULL,
    qualification character varying(200) NOT NULL,
    specialization character varying(150) NOT NULL,
    registration_number character varying(100) NOT NULL,
    is_verified boolean NOT NULL,
    facility_name character varying(200),
    facility_address character varying(300)
);


ALTER TABLE public.doctors OWNER TO healthcare;

--
-- Name: follow_ups; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.follow_ups (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    doctor_id uuid NOT NULL,
    appointment_id uuid,
    due_at timestamp with time zone NOT NULL,
    status character varying(30) NOT NULL,
    notes text,
    created_at timestamp with time zone NOT NULL,
    consultation_id uuid,
    prescription_id uuid,
    reason text NOT NULL,
    instructions text NOT NULL,
    coordination_note text,
    coordination_status character varying(30) DEFAULT 'PENDING'::character varying NOT NULL
);


ALTER TABLE public.follow_ups OWNER TO healthcare;

--
-- Name: medical_history_records; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.medical_history_records (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    recorded_by uuid NOT NULL,
    title character varying(200) NOT NULL,
    details text NOT NULL,
    occurred_on timestamp with time zone,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


ALTER TABLE public.medical_history_records OWNER TO healthcare;

--
-- Name: medical_reports; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.medical_reports (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    uploaded_by uuid NOT NULL,
    file_name character varying(255) NOT NULL,
    storage_key character varying(255) NOT NULL,
    content_type character varying(100) NOT NULL,
    size_bytes integer NOT NULL,
    checksum character varying(128) NOT NULL,
    created_at timestamp with time zone NOT NULL
);


ALTER TABLE public.medical_reports OWNER TO healthcare;

--
-- Name: notification_deliveries; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.notification_deliveries (
    id uuid NOT NULL,
    user_id uuid,
    notification_type character varying(50) NOT NULL,
    channel character varying(20) NOT NULL,
    status character varying(20) NOT NULL,
    provider_message_id character varying(255),
    error_message text,
    sent_at timestamp with time zone,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


ALTER TABLE public.notification_deliveries OWNER TO healthcare;

--
-- Name: notification_preferences; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.notification_preferences (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    email_enabled boolean DEFAULT true NOT NULL,
    sms_enabled boolean DEFAULT true NOT NULL,
    in_app_enabled boolean DEFAULT true NOT NULL,
    appointment_reminders boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL,
    updated_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


ALTER TABLE public.notification_preferences OWNER TO healthcare;

--
-- Name: notifications; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.notifications (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    notification_type character varying(50) NOT NULL,
    title character varying(200) NOT NULL,
    body text NOT NULL,
    is_read boolean NOT NULL,
    created_at timestamp with time zone NOT NULL,
    source_id character varying(150)
);


ALTER TABLE public.notifications OWNER TO healthcare;

--
-- Name: password_reset_tokens; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.password_reset_tokens (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    token_hash character varying(128) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    used_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone
);


ALTER TABLE public.password_reset_tokens OWNER TO healthcare;

--
-- Name: patient_access_grants; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.patient_access_grants (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    doctor_id uuid NOT NULL,
    granted_by uuid NOT NULL,
    expires_at timestamp with time zone,
    revoked_at timestamp with time zone,
    created_at timestamp with time zone NOT NULL
);


ALTER TABLE public.patient_access_grants OWNER TO healthcare;

--
-- Name: patient_allergies; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.patient_allergies (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    recorded_by uuid NOT NULL,
    allergen character varying(200) NOT NULL,
    reaction character varying(500),
    severity character varying(20) DEFAULT 'UNKNOWN'::character varying NOT NULL,
    status character varying(20) DEFAULT 'ACTIVE'::character varying NOT NULL,
    noted_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


ALTER TABLE public.patient_allergies OWNER TO healthcare;

--
-- Name: patient_assignments; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.patient_assignments (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    asha_worker_id uuid NOT NULL,
    assigned_at timestamp with time zone NOT NULL,
    ended_at timestamp with time zone,
    is_current boolean NOT NULL
);


ALTER TABLE public.patient_assignments OWNER TO healthcare;

--
-- Name: patient_condition_statements; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.patient_condition_statements (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    recorded_by uuid NOT NULL,
    text text NOT NULL,
    source_language character varying(35) NOT NULL,
    translations json NOT NULL,
    recorded_at timestamp with time zone NOT NULL
);


ALTER TABLE public.patient_condition_statements OWNER TO healthcare;

--
-- Name: patient_consents; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.patient_consents (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    consent_type character varying(50) NOT NULL,
    status character varying(20) NOT NULL,
    recorded_by uuid NOT NULL,
    evidence_reference text,
    recorded_at timestamp with time zone NOT NULL
);


ALTER TABLE public.patient_consents OWNER TO healthcare;

--
-- Name: patient_medications; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.patient_medications (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    prescribed_by uuid,
    medication_name character varying(200) NOT NULL,
    dosage character varying(100) NOT NULL,
    frequency character varying(100) NOT NULL,
    start_date timestamp with time zone NOT NULL,
    end_date timestamp with time zone,
    is_active boolean DEFAULT true NOT NULL,
    notes text,
    created_at timestamp with time zone DEFAULT CURRENT_TIMESTAMP NOT NULL
);


ALTER TABLE public.patient_medications OWNER TO healthcare;

--
-- Name: patient_messages; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.patient_messages (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    sender_id uuid NOT NULL,
    recipient_id uuid NOT NULL,
    body text NOT NULL,
    sent_at timestamp with time zone NOT NULL,
    read_at timestamp with time zone
);


ALTER TABLE public.patient_messages OWNER TO healthcare;

--
-- Name: patients; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.patients (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    patient_code character varying(50) NOT NULL,
    registered_by_id uuid NOT NULL,
    date_of_birth date,
    gender character varying(20),
    blood_group character varying(5),
    address character varying(300) NOT NULL,
    village character varying(150) NOT NULL,
    district character varying(150) NOT NULL,
    state character varying(100) NOT NULL,
    emergency_contact character varying(15),
    account_status character varying(30) NOT NULL,
    registration_date date NOT NULL
);


ALTER TABLE public.patients OWNER TO healthcare;

--
-- Name: prescription_items; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.prescription_items (
    id uuid NOT NULL,
    prescription_id uuid NOT NULL,
    medicine_name character varying(200) NOT NULL,
    dosage character varying(100) NOT NULL,
    frequency character varying(100) NOT NULL,
    duration character varying(100) NOT NULL,
    instructions character varying(500)
);


ALTER TABLE public.prescription_items OWNER TO healthcare;

--
-- Name: prescriptions; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.prescriptions (
    id uuid NOT NULL,
    consultation_id uuid NOT NULL,
    patient_id uuid NOT NULL,
    doctor_id uuid NOT NULL,
    status character varying(20) NOT NULL,
    issued_at timestamp with time zone,
    finalized_at timestamp with time zone
);


ALTER TABLE public.prescriptions OWNER TO healthcare;

--
-- Name: refresh_sessions; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.refresh_sessions (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    token_hash character varying(128) NOT NULL,
    expires_at timestamp with time zone NOT NULL,
    revoked_at timestamp with time zone,
    replaced_by_id uuid,
    created_at timestamp with time zone NOT NULL
);


ALTER TABLE public.refresh_sessions OWNER TO healthcare;

--
-- Name: users; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.users (
    id uuid NOT NULL,
    full_name character varying(150) NOT NULL,
    phone character varying(15) NOT NULL,
    email character varying(255),
    password_hash character varying(255) NOT NULL,
    role public.user_role NOT NULL,
    is_active boolean NOT NULL,
    preferred_language character varying(10) NOT NULL,
    created_at timestamp with time zone NOT NULL,
    updated_at timestamp with time zone NOT NULL,
    password_set_at timestamp with time zone
);


ALTER TABLE public.users OWNER TO healthcare;

--
-- Name: vital_records; Type: TABLE; Schema: public; Owner: healthcare
--

CREATE TABLE public.vital_records (
    id uuid NOT NULL,
    patient_id uuid NOT NULL,
    recorded_by uuid NOT NULL,
    temperature_c double precision,
    pulse_rate integer,
    systolic_bp integer,
    diastolic_bp integer,
    respiratory_rate integer,
    oxygen_saturation double precision,
    weight_kg double precision,
    notes text,
    recorded_at timestamp with time zone NOT NULL,
    blood_sugar_mg_dl double precision
);


ALTER TABLE public.vital_records OWNER TO healthcare;

--
-- Data for Name: account_activation_tokens; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.account_activation_tokens (id, user_id, token_hash, expires_at, used_at, created_at, revoked_at) FROM stdin;
c4b61c84-b4ff-45e3-9634-ac9786f3f6e2	c02ba25f-f283-46ee-992c-9db8db71e209	1d0c236c7e5975181d1f2ccee9155be430c19ea6dc56b0601bb2c32b313b5acb	2026-11-16 11:46:17.527968+00	\N	2026-11-15 11:46:17.527968+00	2026-11-15 11:50:11.830781+00
9de0b94a-26ec-44dc-89e3-d7890614a4ce	c02ba25f-f283-46ee-992c-9db8db71e209	740f2d36160f36b592830982d885fd81978e756cf0ad08accba3f628cc27640f	2026-11-16 11:50:11.830781+00	\N	2026-11-15 11:50:11.830781+00	2026-11-15 11:54:27.812766+00
90a8cbad-505c-4fc6-9fb1-f0db28f80e96	c02ba25f-f283-46ee-992c-9db8db71e209	c177ed9cf5b0fc6d34495aca548bdd1b740344d72633eeb9f5d5ed98b5d53479	2026-11-16 11:54:27.812766+00	2026-11-15 11:54:28.032429+00	2026-11-15 11:54:27.812766+00	\N
d2b7a76d-5eef-4a63-b0e9-37282f3cc00e	836ca35c-0f56-424e-8677-d3d974f56275	1b4b51b932833e00b492394819673ef0dd424191dd9974b9cc1bf076800fdf90	2026-11-16 12:03:22.412129+00	\N	2026-11-15 12:03:22.412129+00	\N
\.


--
-- Data for Name: alembic_version; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.alembic_version (version_num) FROM stdin;
20261104_condition_statements
\.


--
-- Data for Name: appointment_reminders; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.appointment_reminders (id, appointment_id, reminder_key, due_at, status, attempts, next_attempt_at, sent_at, last_error, created_at, scheduled_for) FROM stdin;
\.


--
-- Data for Name: appointment_status_history; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.appointment_status_history (id, appointment_id, status, changed_by, note, changed_at) FROM stdin;
\.


--
-- Data for Name: appointments; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.appointments (id, patient_id, doctor_id, scheduled_by, scheduled_at, status, reason, notes, created_at, scheduled_end_at) FROM stdin;
\.


--
-- Data for Name: asha_workers; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.asha_workers (id, user_id, worker_code, village, district, state) FROM stdin;
c4c07c22-1e71-460e-a9c2-0e72b32046f6	836ca35c-0f56-424e-8677-d3d974f56275	ASHA-C272CC93	madhavpur	sikar	Rajasthan
\.


--
-- Data for Name: audit_logs; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.audit_logs (id, actor_id, action, resource_type, resource_id, metadata_json, created_at) FROM stdin;
ddd5d2d0-0840-4712-8db5-c78a65ce3551	\N	BOOTSTRAP_ADMIN	user	c02ba25f-f283-46ee-992c-9db8db71e209	\N	2026-11-15 11:46:17.553933+00
ae3fd9c1-de99-4c03-abb2-d060ccff6332	\N	REGENERATE_ACTIVATION_TOKEN	user	c02ba25f-f283-46ee-992c-9db8db71e209	\N	2026-11-15 11:50:11.854665+00
09d2f48e-dd73-40f7-8bc1-dcd0f3b050e0	c02ba25f-f283-46ee-992c-9db8db71e209	ACTIVATE_ACCOUNT	user	c02ba25f-f283-46ee-992c-9db8db71e209	\N	2026-11-15 11:54:28.267708+00
03f4bf4a-b68d-442b-b547-d6e40e0de9fd	c02ba25f-f283-46ee-992c-9db8db71e209	CREATE_ASHA_WORKER	asha_worker	None	\N	2026-11-15 12:03:22.625463+00
\.


--
-- Data for Name: consultations; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.consultations (id, appointment_id, patient_id, doctor_id, diagnosis, treatment_plan, notes, finalized_at, created_at) FROM stdin;
\.


--
-- Data for Name: doctors; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.doctors (id, user_id, doctor_code, qualification, specialization, registration_number, is_verified, facility_name, facility_address) FROM stdin;
\.


--
-- Data for Name: follow_ups; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.follow_ups (id, patient_id, doctor_id, appointment_id, due_at, status, notes, created_at, consultation_id, prescription_id, reason, instructions, coordination_note, coordination_status) FROM stdin;
\.


--
-- Data for Name: medical_history_records; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.medical_history_records (id, patient_id, recorded_by, title, details, occurred_on, created_at) FROM stdin;
\.


--
-- Data for Name: medical_reports; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.medical_reports (id, patient_id, uploaded_by, file_name, storage_key, content_type, size_bytes, checksum, created_at) FROM stdin;
\.


--
-- Data for Name: notification_deliveries; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.notification_deliveries (id, user_id, notification_type, channel, status, provider_message_id, error_message, sent_at, created_at) FROM stdin;
\.


--
-- Data for Name: notification_preferences; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.notification_preferences (id, user_id, email_enabled, sms_enabled, in_app_enabled, appointment_reminders, created_at, updated_at) FROM stdin;
\.


--
-- Data for Name: notifications; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.notifications (id, user_id, notification_type, title, body, is_read, created_at, source_id) FROM stdin;
\.


--
-- Data for Name: password_reset_tokens; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.password_reset_tokens (id, user_id, token_hash, expires_at, used_at, created_at, revoked_at) FROM stdin;
\.


--
-- Data for Name: patient_access_grants; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.patient_access_grants (id, patient_id, doctor_id, granted_by, expires_at, revoked_at, created_at) FROM stdin;
\.


--
-- Data for Name: patient_allergies; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.patient_allergies (id, patient_id, recorded_by, allergen, reaction, severity, status, noted_at) FROM stdin;
\.


--
-- Data for Name: patient_assignments; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.patient_assignments (id, patient_id, asha_worker_id, assigned_at, ended_at, is_current) FROM stdin;
\.


--
-- Data for Name: patient_condition_statements; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.patient_condition_statements (id, patient_id, recorded_by, text, source_language, translations, recorded_at) FROM stdin;
\.


--
-- Data for Name: patient_consents; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.patient_consents (id, patient_id, consent_type, status, recorded_by, evidence_reference, recorded_at) FROM stdin;
\.


--
-- Data for Name: patient_medications; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.patient_medications (id, patient_id, prescribed_by, medication_name, dosage, frequency, start_date, end_date, is_active, notes, created_at) FROM stdin;
\.


--
-- Data for Name: patient_messages; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.patient_messages (id, patient_id, sender_id, recipient_id, body, sent_at, read_at) FROM stdin;
\.


--
-- Data for Name: patients; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.patients (id, user_id, patient_code, registered_by_id, date_of_birth, gender, blood_group, address, village, district, state, emergency_contact, account_status, registration_date) FROM stdin;
\.


--
-- Data for Name: prescription_items; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.prescription_items (id, prescription_id, medicine_name, dosage, frequency, duration, instructions) FROM stdin;
\.


--
-- Data for Name: prescriptions; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.prescriptions (id, consultation_id, patient_id, doctor_id, status, issued_at, finalized_at) FROM stdin;
\.


--
-- Data for Name: refresh_sessions; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.refresh_sessions (id, user_id, token_hash, expires_at, revoked_at, replaced_by_id, created_at) FROM stdin;
e3da6501-5796-4742-96e0-22f502b2bfbc	c02ba25f-f283-46ee-992c-9db8db71e209	eced3938179d3e36c0f4e025cc3e49e33133d1d48f250a4839b6eb20555dfaf3	2026-12-15 11:58:56.784436+00	\N	\N	2026-11-15 11:58:56.791356+00
\.


--
-- Data for Name: users; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.users (id, full_name, phone, email, password_hash, role, is_active, preferred_language, created_at, updated_at, password_set_at) FROM stdin;
c02ba25f-f283-46ee-992c-9db8db71e209	sachin sheshma	8107480733	\N	$argon2id$v=19$m=65536,t=3,p=4$KwVAvUgygb2QgW4XQC42YA$8W/jhmgpjgwfz0wAaH6BBbpHcpGYHhuHu77aAmgWGVQ	ADMIN	t	en	2026-11-15 11:46:17.517782+00	2026-11-15 11:54:28.274666+00	2026-11-15 11:54:28.032429+00
836ca35c-0f56-424e-8677-d3d974f56275	Smera	9773651480	\N	$argon2id$v=19$m=65536,t=3,p=4$cLwUx1bISOW3d1oHaXoffA$dnWE+VFWZO0hIRtwB5DjT8llSNUvLmv4d/uiDVEAXqc	ASHA	t	en	2026-11-15 12:03:22.586047+00	2026-11-15 12:03:22.586056+00	\N
\.


--
-- Data for Name: vital_records; Type: TABLE DATA; Schema: public; Owner: healthcare
--

COPY public.vital_records (id, patient_id, recorded_by, temperature_c, pulse_rate, systolic_bp, diastolic_bp, respiratory_rate, oxygen_saturation, weight_kg, notes, recorded_at, blood_sugar_mg_dl) FROM stdin;
\.


--
-- Name: account_activation_tokens account_activation_tokens_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.account_activation_tokens
    ADD CONSTRAINT account_activation_tokens_pkey PRIMARY KEY (id);


--
-- Name: account_activation_tokens account_activation_tokens_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.account_activation_tokens
    ADD CONSTRAINT account_activation_tokens_token_hash_key UNIQUE (token_hash);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: appointment_reminders appointment_reminders_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.appointment_reminders
    ADD CONSTRAINT appointment_reminders_pkey PRIMARY KEY (id);


--
-- Name: appointment_status_history appointment_status_history_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.appointment_status_history
    ADD CONSTRAINT appointment_status_history_pkey PRIMARY KEY (id);


--
-- Name: appointments appointments_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.appointments
    ADD CONSTRAINT appointments_pkey PRIMARY KEY (id);


--
-- Name: asha_workers asha_workers_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.asha_workers
    ADD CONSTRAINT asha_workers_pkey PRIMARY KEY (id);


--
-- Name: asha_workers asha_workers_user_id_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.asha_workers
    ADD CONSTRAINT asha_workers_user_id_key UNIQUE (user_id);


--
-- Name: asha_workers asha_workers_worker_code_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.asha_workers
    ADD CONSTRAINT asha_workers_worker_code_key UNIQUE (worker_code);


--
-- Name: audit_logs audit_logs_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_pkey PRIMARY KEY (id);


--
-- Name: consultations consultations_appointment_id_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.consultations
    ADD CONSTRAINT consultations_appointment_id_key UNIQUE (appointment_id);


--
-- Name: consultations consultations_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.consultations
    ADD CONSTRAINT consultations_pkey PRIMARY KEY (id);


--
-- Name: doctors doctors_doctor_code_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.doctors
    ADD CONSTRAINT doctors_doctor_code_key UNIQUE (doctor_code);


--
-- Name: doctors doctors_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.doctors
    ADD CONSTRAINT doctors_pkey PRIMARY KEY (id);


--
-- Name: doctors doctors_registration_number_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.doctors
    ADD CONSTRAINT doctors_registration_number_key UNIQUE (registration_number);


--
-- Name: doctors doctors_user_id_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.doctors
    ADD CONSTRAINT doctors_user_id_key UNIQUE (user_id);


--
-- Name: follow_ups follow_ups_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.follow_ups
    ADD CONSTRAINT follow_ups_pkey PRIMARY KEY (id);


--
-- Name: medical_history_records medical_history_records_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.medical_history_records
    ADD CONSTRAINT medical_history_records_pkey PRIMARY KEY (id);


--
-- Name: medical_reports medical_reports_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.medical_reports
    ADD CONSTRAINT medical_reports_pkey PRIMARY KEY (id);


--
-- Name: medical_reports medical_reports_storage_key_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.medical_reports
    ADD CONSTRAINT medical_reports_storage_key_key UNIQUE (storage_key);


--
-- Name: notification_deliveries notification_deliveries_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.notification_deliveries
    ADD CONSTRAINT notification_deliveries_pkey PRIMARY KEY (id);


--
-- Name: notification_preferences notification_preferences_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.notification_preferences
    ADD CONSTRAINT notification_preferences_pkey PRIMARY KEY (id);


--
-- Name: notification_preferences notification_preferences_user_id_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.notification_preferences
    ADD CONSTRAINT notification_preferences_user_id_key UNIQUE (user_id);


--
-- Name: notifications notifications_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_pkey PRIMARY KEY (id);


--
-- Name: password_reset_tokens password_reset_tokens_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.password_reset_tokens
    ADD CONSTRAINT password_reset_tokens_pkey PRIMARY KEY (id);


--
-- Name: password_reset_tokens password_reset_tokens_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.password_reset_tokens
    ADD CONSTRAINT password_reset_tokens_token_hash_key UNIQUE (token_hash);


--
-- Name: patient_access_grants patient_access_grants_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_access_grants
    ADD CONSTRAINT patient_access_grants_pkey PRIMARY KEY (id);


--
-- Name: patient_allergies patient_allergies_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_allergies
    ADD CONSTRAINT patient_allergies_pkey PRIMARY KEY (id);


--
-- Name: patient_assignments patient_assignments_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_assignments
    ADD CONSTRAINT patient_assignments_pkey PRIMARY KEY (id);


--
-- Name: patient_condition_statements patient_condition_statements_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_condition_statements
    ADD CONSTRAINT patient_condition_statements_pkey PRIMARY KEY (id);


--
-- Name: patient_consents patient_consents_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_consents
    ADD CONSTRAINT patient_consents_pkey PRIMARY KEY (id);


--
-- Name: patient_medications patient_medications_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_medications
    ADD CONSTRAINT patient_medications_pkey PRIMARY KEY (id);


--
-- Name: patient_messages patient_messages_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_messages
    ADD CONSTRAINT patient_messages_pkey PRIMARY KEY (id);


--
-- Name: patients patients_patient_code_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patients
    ADD CONSTRAINT patients_patient_code_key UNIQUE (patient_code);


--
-- Name: patients patients_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patients
    ADD CONSTRAINT patients_pkey PRIMARY KEY (id);


--
-- Name: patients patients_user_id_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patients
    ADD CONSTRAINT patients_user_id_key UNIQUE (user_id);


--
-- Name: prescription_items prescription_items_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.prescription_items
    ADD CONSTRAINT prescription_items_pkey PRIMARY KEY (id);


--
-- Name: prescriptions prescriptions_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.prescriptions
    ADD CONSTRAINT prescriptions_pkey PRIMARY KEY (id);


--
-- Name: refresh_sessions refresh_sessions_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.refresh_sessions
    ADD CONSTRAINT refresh_sessions_pkey PRIMARY KEY (id);


--
-- Name: refresh_sessions refresh_sessions_token_hash_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.refresh_sessions
    ADD CONSTRAINT refresh_sessions_token_hash_key UNIQUE (token_hash);


--
-- Name: appointment_reminders uq_appointment_reminder_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.appointment_reminders
    ADD CONSTRAINT uq_appointment_reminder_key UNIQUE (appointment_id, reminder_key);


--
-- Name: notifications uq_notification_user_type_source; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT uq_notification_user_type_source UNIQUE (user_id, notification_type, source_id);


--
-- Name: users users_email_key; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_email_key UNIQUE (email);


--
-- Name: users users_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.users
    ADD CONSTRAINT users_pkey PRIMARY KEY (id);


--
-- Name: vital_records vital_records_pkey; Type: CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.vital_records
    ADD CONSTRAINT vital_records_pkey PRIMARY KEY (id);


--
-- Name: ix_account_activation_tokens_user_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_account_activation_tokens_user_id ON public.account_activation_tokens USING btree (user_id);


--
-- Name: ix_appointment_reminders_appointment_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_appointment_reminders_appointment_id ON public.appointment_reminders USING btree (appointment_id);


--
-- Name: ix_appointment_reminders_due_at; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_appointment_reminders_due_at ON public.appointment_reminders USING btree (due_at);


--
-- Name: ix_appointment_reminders_status; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_appointment_reminders_status ON public.appointment_reminders USING btree (status);


--
-- Name: ix_appointment_status_history_appointment_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_appointment_status_history_appointment_id ON public.appointment_status_history USING btree (appointment_id);


--
-- Name: ix_appointments_doctor_active_slot; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_appointments_doctor_active_slot ON public.appointments USING btree (doctor_id, status, scheduled_at, scheduled_end_at);


--
-- Name: ix_appointments_doctor_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_appointments_doctor_id ON public.appointments USING btree (doctor_id);


--
-- Name: ix_appointments_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_appointments_patient_id ON public.appointments USING btree (patient_id);


--
-- Name: ix_appointments_scheduled_at; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_appointments_scheduled_at ON public.appointments USING btree (scheduled_at);


--
-- Name: ix_appointments_status; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_appointments_status ON public.appointments USING btree (status);


--
-- Name: ix_audit_logs_actor_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_audit_logs_actor_id ON public.audit_logs USING btree (actor_id);


--
-- Name: ix_audit_logs_created_at; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_audit_logs_created_at ON public.audit_logs USING btree (created_at);


--
-- Name: ix_consultations_doctor_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_consultations_doctor_id ON public.consultations USING btree (doctor_id);


--
-- Name: ix_consultations_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_consultations_patient_id ON public.consultations USING btree (patient_id);


--
-- Name: ix_follow_ups_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_follow_ups_patient_id ON public.follow_ups USING btree (patient_id);


--
-- Name: ix_medical_history_records_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_medical_history_records_patient_id ON public.medical_history_records USING btree (patient_id);


--
-- Name: ix_medical_reports_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_medical_reports_patient_id ON public.medical_reports USING btree (patient_id);


--
-- Name: ix_notification_deliveries_status; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_notification_deliveries_status ON public.notification_deliveries USING btree (status);


--
-- Name: ix_notification_deliveries_user_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_notification_deliveries_user_id ON public.notification_deliveries USING btree (user_id);


--
-- Name: ix_notifications_user_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_notifications_user_id ON public.notifications USING btree (user_id);


--
-- Name: ix_password_reset_tokens_user_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_password_reset_tokens_user_id ON public.password_reset_tokens USING btree (user_id);


--
-- Name: ix_patient_access_grants_doctor_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_patient_access_grants_doctor_id ON public.patient_access_grants USING btree (doctor_id);


--
-- Name: ix_patient_access_grants_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_patient_access_grants_patient_id ON public.patient_access_grants USING btree (patient_id);


--
-- Name: ix_patient_allergies_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_patient_allergies_patient_id ON public.patient_allergies USING btree (patient_id);


--
-- Name: ix_patient_condition_statements_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_patient_condition_statements_patient_id ON public.patient_condition_statements USING btree (patient_id);


--
-- Name: ix_patient_condition_statements_recorded_at; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_patient_condition_statements_recorded_at ON public.patient_condition_statements USING btree (recorded_at);


--
-- Name: ix_patient_medications_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_patient_medications_patient_id ON public.patient_medications USING btree (patient_id);


--
-- Name: ix_patient_messages_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_patient_messages_patient_id ON public.patient_messages USING btree (patient_id);


--
-- Name: ix_prescription_items_prescription_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_prescription_items_prescription_id ON public.prescription_items USING btree (prescription_id);


--
-- Name: ix_prescriptions_consultation_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_prescriptions_consultation_id ON public.prescriptions USING btree (consultation_id);


--
-- Name: ix_prescriptions_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_prescriptions_patient_id ON public.prescriptions USING btree (patient_id);


--
-- Name: ix_refresh_sessions_user_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_refresh_sessions_user_id ON public.refresh_sessions USING btree (user_id);


--
-- Name: ix_users_phone; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE UNIQUE INDEX ix_users_phone ON public.users USING btree (phone);


--
-- Name: ix_vital_records_patient_id; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_vital_records_patient_id ON public.vital_records USING btree (patient_id);


--
-- Name: ix_vital_records_recorded_at; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE INDEX ix_vital_records_recorded_at ON public.vital_records USING btree (recorded_at);


--
-- Name: uq_current_patient_assignment; Type: INDEX; Schema: public; Owner: healthcare
--

CREATE UNIQUE INDEX uq_current_patient_assignment ON public.patient_assignments USING btree (patient_id) WHERE (is_current IS TRUE);


--
-- Name: account_activation_tokens account_activation_tokens_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.account_activation_tokens
    ADD CONSTRAINT account_activation_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: appointment_reminders appointment_reminders_appointment_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.appointment_reminders
    ADD CONSTRAINT appointment_reminders_appointment_id_fkey FOREIGN KEY (appointment_id) REFERENCES public.appointments(id);


--
-- Name: appointment_status_history appointment_status_history_appointment_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.appointment_status_history
    ADD CONSTRAINT appointment_status_history_appointment_id_fkey FOREIGN KEY (appointment_id) REFERENCES public.appointments(id);


--
-- Name: appointment_status_history appointment_status_history_changed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.appointment_status_history
    ADD CONSTRAINT appointment_status_history_changed_by_fkey FOREIGN KEY (changed_by) REFERENCES public.users(id);


--
-- Name: appointments appointments_doctor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.appointments
    ADD CONSTRAINT appointments_doctor_id_fkey FOREIGN KEY (doctor_id) REFERENCES public.doctors(id);


--
-- Name: appointments appointments_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.appointments
    ADD CONSTRAINT appointments_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: appointments appointments_scheduled_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.appointments
    ADD CONSTRAINT appointments_scheduled_by_fkey FOREIGN KEY (scheduled_by) REFERENCES public.users(id);


--
-- Name: asha_workers asha_workers_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.asha_workers
    ADD CONSTRAINT asha_workers_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: audit_logs audit_logs_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.audit_logs
    ADD CONSTRAINT audit_logs_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.users(id);


--
-- Name: consultations consultations_appointment_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.consultations
    ADD CONSTRAINT consultations_appointment_id_fkey FOREIGN KEY (appointment_id) REFERENCES public.appointments(id);


--
-- Name: consultations consultations_doctor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.consultations
    ADD CONSTRAINT consultations_doctor_id_fkey FOREIGN KEY (doctor_id) REFERENCES public.doctors(id);


--
-- Name: consultations consultations_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.consultations
    ADD CONSTRAINT consultations_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: doctors doctors_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.doctors
    ADD CONSTRAINT doctors_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: follow_ups fk_follow_ups_consultation_id_consultations; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.follow_ups
    ADD CONSTRAINT fk_follow_ups_consultation_id_consultations FOREIGN KEY (consultation_id) REFERENCES public.consultations(id);


--
-- Name: follow_ups fk_follow_ups_prescription_id_prescriptions; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.follow_ups
    ADD CONSTRAINT fk_follow_ups_prescription_id_prescriptions FOREIGN KEY (prescription_id) REFERENCES public.prescriptions(id);


--
-- Name: follow_ups follow_ups_appointment_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.follow_ups
    ADD CONSTRAINT follow_ups_appointment_id_fkey FOREIGN KEY (appointment_id) REFERENCES public.appointments(id);


--
-- Name: follow_ups follow_ups_doctor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.follow_ups
    ADD CONSTRAINT follow_ups_doctor_id_fkey FOREIGN KEY (doctor_id) REFERENCES public.doctors(id);


--
-- Name: follow_ups follow_ups_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.follow_ups
    ADD CONSTRAINT follow_ups_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: medical_history_records medical_history_records_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.medical_history_records
    ADD CONSTRAINT medical_history_records_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: medical_history_records medical_history_records_recorded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.medical_history_records
    ADD CONSTRAINT medical_history_records_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES public.users(id);


--
-- Name: medical_reports medical_reports_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.medical_reports
    ADD CONSTRAINT medical_reports_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: medical_reports medical_reports_uploaded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.medical_reports
    ADD CONSTRAINT medical_reports_uploaded_by_fkey FOREIGN KEY (uploaded_by) REFERENCES public.users(id);


--
-- Name: notification_deliveries notification_deliveries_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.notification_deliveries
    ADD CONSTRAINT notification_deliveries_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: notification_preferences notification_preferences_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.notification_preferences
    ADD CONSTRAINT notification_preferences_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: notifications notifications_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.notifications
    ADD CONSTRAINT notifications_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: password_reset_tokens password_reset_tokens_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.password_reset_tokens
    ADD CONSTRAINT password_reset_tokens_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: patient_access_grants patient_access_grants_doctor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_access_grants
    ADD CONSTRAINT patient_access_grants_doctor_id_fkey FOREIGN KEY (doctor_id) REFERENCES public.doctors(id);


--
-- Name: patient_access_grants patient_access_grants_granted_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_access_grants
    ADD CONSTRAINT patient_access_grants_granted_by_fkey FOREIGN KEY (granted_by) REFERENCES public.users(id);


--
-- Name: patient_access_grants patient_access_grants_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_access_grants
    ADD CONSTRAINT patient_access_grants_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: patient_allergies patient_allergies_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_allergies
    ADD CONSTRAINT patient_allergies_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: patient_allergies patient_allergies_recorded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_allergies
    ADD CONSTRAINT patient_allergies_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES public.users(id);


--
-- Name: patient_assignments patient_assignments_asha_worker_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_assignments
    ADD CONSTRAINT patient_assignments_asha_worker_id_fkey FOREIGN KEY (asha_worker_id) REFERENCES public.asha_workers(id);


--
-- Name: patient_assignments patient_assignments_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_assignments
    ADD CONSTRAINT patient_assignments_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: patient_condition_statements patient_condition_statements_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_condition_statements
    ADD CONSTRAINT patient_condition_statements_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: patient_condition_statements patient_condition_statements_recorded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_condition_statements
    ADD CONSTRAINT patient_condition_statements_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES public.users(id);


--
-- Name: patient_consents patient_consents_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_consents
    ADD CONSTRAINT patient_consents_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: patient_consents patient_consents_recorded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_consents
    ADD CONSTRAINT patient_consents_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES public.users(id);


--
-- Name: patient_medications patient_medications_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_medications
    ADD CONSTRAINT patient_medications_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: patient_medications patient_medications_prescribed_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_medications
    ADD CONSTRAINT patient_medications_prescribed_by_fkey FOREIGN KEY (prescribed_by) REFERENCES public.users(id);


--
-- Name: patient_messages patient_messages_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_messages
    ADD CONSTRAINT patient_messages_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: patient_messages patient_messages_recipient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_messages
    ADD CONSTRAINT patient_messages_recipient_id_fkey FOREIGN KEY (recipient_id) REFERENCES public.users(id);


--
-- Name: patient_messages patient_messages_sender_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patient_messages
    ADD CONSTRAINT patient_messages_sender_id_fkey FOREIGN KEY (sender_id) REFERENCES public.users(id);


--
-- Name: patients patients_registered_by_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patients
    ADD CONSTRAINT patients_registered_by_id_fkey FOREIGN KEY (registered_by_id) REFERENCES public.asha_workers(id);


--
-- Name: patients patients_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.patients
    ADD CONSTRAINT patients_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: prescription_items prescription_items_prescription_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.prescription_items
    ADD CONSTRAINT prescription_items_prescription_id_fkey FOREIGN KEY (prescription_id) REFERENCES public.prescriptions(id);


--
-- Name: prescriptions prescriptions_consultation_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.prescriptions
    ADD CONSTRAINT prescriptions_consultation_id_fkey FOREIGN KEY (consultation_id) REFERENCES public.consultations(id);


--
-- Name: prescriptions prescriptions_doctor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.prescriptions
    ADD CONSTRAINT prescriptions_doctor_id_fkey FOREIGN KEY (doctor_id) REFERENCES public.doctors(id);


--
-- Name: prescriptions prescriptions_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.prescriptions
    ADD CONSTRAINT prescriptions_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: refresh_sessions refresh_sessions_user_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.refresh_sessions
    ADD CONSTRAINT refresh_sessions_user_id_fkey FOREIGN KEY (user_id) REFERENCES public.users(id);


--
-- Name: vital_records vital_records_patient_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.vital_records
    ADD CONSTRAINT vital_records_patient_id_fkey FOREIGN KEY (patient_id) REFERENCES public.patients(id);


--
-- Name: vital_records vital_records_recorded_by_fkey; Type: FK CONSTRAINT; Schema: public; Owner: healthcare
--

ALTER TABLE ONLY public.vital_records
    ADD CONSTRAINT vital_records_recorded_by_fkey FOREIGN KEY (recorded_by) REFERENCES public.users(id);


--
-- PostgreSQL database dump complete
--

\unrestrict FdChHeWluSmSUD94ohZea2rlv7A3SasP2JkHQaWthx1mR2Iofo5jh4MddkPJ87L

