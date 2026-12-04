-- PostgreSQL Row-Level Security (RLS) policy definition for KisanVaani private tables.
-- Active runtime also enforces identical RBAC rules in DataRepository when running on SQLite.

ALTER TABLE farmers ENABLE ROW LEVEL SECURITY;
ALTER TABLE orders ENABLE ROW LEVEL SECURITY;
ALTER TABLE loans ENABLE ROW LEVEL SECURITY;
ALTER TABLE ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE insurance_claims ENABLE ROW LEVEL SECURITY;
ALTER TABLE subsidy_applications ENABLE ROW LEVEL SECURITY;
ALTER TABLE storage_bookings ENABLE ROW LEVEL SECURITY;

-- Example RLS policy using session variables app.actor_id, app.actor_role, app.actor_district:
CREATE POLICY farmer_self_or_district_officer ON loans
FOR SELECT USING (
    (current_setting('app.actor_role', true) = 'farmer' AND farmer_id = current_setting('app.actor_id', true))
    OR (
        current_setting('app.actor_role', true) = 'field_officer'
        AND farmer_id IN (
            SELECT farmer_id FROM farmers WHERE district = current_setting('app.actor_district', true)
        )
    )
);
