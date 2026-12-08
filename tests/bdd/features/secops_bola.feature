Feature: SecOps / BOLA authorization boundaries
  As a security engineer
  I want strict JWT and owner-scoped BOLA checks
  So that tenants cannot read or mutate each other's data

  Scenario: Authenticated owner can read their account
    Given an API client with JWT authentication
    When alice creates a BTC account
    Then alice can read it and bob is forbidden

  Scenario: Invalid or missing token returns 401
    Given an API client with JWT authentication
    When carol creates a BTC account
    Then a missing or invalid token returns 401

  Scenario: Owner mismatch on create is forbidden
    Given an API client with JWT authentication
    When bob creates an account owned by alice
    Then the create is rejected with 403

  Scenario: Transaction without JWT returns 401
    Given an API client with JWT authentication
    When dave creates an account and posts a transaction without a token
    Then the transaction returns 401
