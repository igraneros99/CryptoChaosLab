Feature: Concurrency and owner-scoped idempotency
  As a ledger operator
  I want idempotency keys scoped per owner and race-safe withdrawals
  So that double-spend and duplicate replays are safe

  Scenario: Owner-scoped idempotency keys are distinct per owner
    Given an API client
    When alice and bob each deposit 1.0 with the shared key "shared-key"
    Then their transactions have distinct ids

  Scenario: Concurrent withdrawals cannot double-spend
    Given an API client
    When 10 concurrent withdrawals of 1.0 BTC are issued on the same account
    Then exactly 10 settle and the final balance is 0.0 BTC
