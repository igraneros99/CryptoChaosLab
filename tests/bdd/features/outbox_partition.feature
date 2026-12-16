Feature: Outbox events survive broker partition
  As a ledger operator
  I want ledger events to land in Redis/Azurite with no loss or duplicates
  Even when the broker is partitioned during active writes

  Scenario: Partitioned broker loses nothing and duplicates nothing
    Given a ledger with active deposits during a broker partition
    When the relay retries through the partition
    Then all ledger events are PROCESSED exactly once
