Feature: Double-entry ledger invariants
  As a ledger operator
  I want every transaction to balance at DECIMAL(36,18) precision
  So that the bookkeeping invariant always holds

  Scenario: Deposit settles with zero-sum entries
    Given a fresh ledger with a fee pool and a user account
    When a deposit of 5.0 BTC is settled
    Then the transaction is SETTLED and its entries sum to zero
    And the user account balance is 15.0 BTC

  Scenario: Withdrawal settles with zero-sum entries
    Given a fresh ledger with a fee pool and a user account
    When a withdrawal of 4.0 BTC is settled
    Then the transaction is SETTLED and its entries sum to zero
    And the user account balance is 6.0 BTC
