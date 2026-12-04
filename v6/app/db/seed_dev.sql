-- Development-only sample data for the transactions table (schema.sql first).
-- Safe to re-run: existing references are left untouched.
INSERT INTO transactions (reference, status, transaction_type, created_at) VALUES
  ('TXN-2026-0001', 'successful', 'dealer_onboarding_fee_waiver', NOW() - INTERVAL '1 day'),
  ('TXN-2026-0002', 'successful', 'warranty_claim_settlement',    NOW() - INTERVAL '2 days'),
  ('TXN-2026-0003', 'pending',    'spare_parts_credit_note',      NOW() - INTERVAL '2 days'),
  ('TXN-2026-0004', 'failed',     'dealer_incentive_accrual',     NOW() - INTERVAL '3 days'),
  ('TXN-2026-0005', 'successful', 'service_contract_renewal',     NOW() - INTERVAL '4 days'),
  ('TXN-2026-0006', 'processing', 'fleet_invoice_adjustment',     NOW() - INTERVAL '4 days'),
  ('TXN-2026-0007', 'successful', 'warranty_claim_settlement',    NOW() - INTERVAL '5 days'),
  ('TXN-2026-0008', 'failed',     'spare_parts_credit_note',      NOW() - INTERVAL '6 days'),
  ('TXN-2026-0009', 'pending',    'dealer_incentive_accrual',     NOW() - INTERVAL '7 days'),
  ('TXN-2026-0010', 'successful', 'fleet_invoice_adjustment',     NOW() - INTERVAL '8 days'),
  ('TXN-2026-0011', 'successful', 'dealer_onboarding_fee_waiver', NOW() - INTERVAL '9 days'),
  ('TXN-2026-0012', 'failed',     'warranty_claim_settlement',    NOW() - INTERVAL '10 days')
ON CONFLICT (reference) DO NOTHING;
