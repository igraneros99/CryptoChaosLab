Feature: Worker settlement and Azurite archival
  As an operator
  I want settled transactions archived to Azurite audit-snapshots
  So that I have an immutable audit trail

  Scenario: Snapshot archival uploads a blob
    Given an Azurite blob container is reachable
    When a snapshot is uploaded
    Then a blob exists in the audit-snapshots container

  Scenario: Worker process verifies zero-sum entries
    Given a settled transaction exists in the ledger
    When the worker process step runs for the transaction
    Then the worker reports SETTLED for the transaction
