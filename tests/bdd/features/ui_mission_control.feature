Feature: HTMX Mission Control UI flows
  As a dashboard user
  I want to load the wallet and Mission Control pages
  So that I can monitor the ledger

  Scenario: Wallet home page loads
    Given the wallet home page is loaded
    Then the header title is visible

  Scenario: Alice workspace creates a BTC account
    Given the wallet home page is loaded
    When alice switches to her workspace
    And alice creates a BTC account with balance 0
    Then the account card appears

  Scenario: Mission Control page and feed load
    Given the Mission Control page is loaded
    Then the mission feed is visible
