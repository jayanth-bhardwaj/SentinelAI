-- Install as the staging store schema owner. Grant SELECT on this view only.
CREATE OR REPLACE VIEW public.sentinel_store_events AS
SELECT a.id, a.at, a.action, a.outcome, a.trace_id,
       CASE WHEN a.entity_type = 'job' THEN j.order_id::text ELSE a.entity_id END AS order_ref
FROM public.audit_events a
LEFT JOIN public.jobs j ON a.entity_type = 'job' AND j.id::text = a.entity_id
WHERE (a.entity_type = 'order' AND a.action IN
       ('order_created','order_cancelled','reservation_expired','order_expired','payment'))
   OR (a.entity_type = 'job' AND a.action = 'job_receipt' AND j.type = 'receipt');
REVOKE ALL ON public.sentinel_store_events FROM PUBLIC;
