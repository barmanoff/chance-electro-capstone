# Agent 3 of 3 — decides whether the job is worth taking.

Feature: Profitability Advisor — decide whether the job is worth taking
  As the Chance Electro owner
  I want revenue minus crew cost, with a clear GO/NO-GO against a target margin
  So that I do not take on jobs that lose money

  Background:
    Given a structured project received from the Project Analyst
    And the Chance Electro work price list (USD) is available through the pricing tool
    And a cost model and a target margin are set in the sandbox

  Scenario: Compute work revenue from the price list
    When the advisor evaluates profitability
    Then it prices each work operation as quantity times its unit price in USD
    And it reports the work revenue as the sum of those lines

  Scenario: Shares model — a margin at or above the target yields GO
    Given the sandbox cost model is "shares"
    And the crew, foreman, overhead and subcontractor shares leave a margin at or above the target
    When the advisor evaluates profitability
    Then gross profit is work revenue minus total cost
    And it reports the margin percent
    And it recommends GO

  Scenario: A margin below the target yields a NO-GO with a reason
    Given the costs leave a margin below the target
    When the advisor evaluates profitability
    Then it reports the margin percent
    And it recommends NO-GO and states the reason

  Scenario: Hourly model — cost is crew rates times time on site
    Given the sandbox cost model is "hourly"
    And installer and foreman hourly rates, hours per day and days on site are set
    When the advisor evaluates profitability
    Then total cost is the crew cost over those days plus overhead and subcontractor
    And it reports the maximum days on site that still keep the margin at the target

  Scenario: The sandbox drives the verdict
    Given the same project priced at the same work revenue
    When the target margin or the crew cost is raised in the sandbox
    Then the margin percent changes
    And a high enough cost or target flips the verdict from GO to NO-GO

  Scenario: An unready project does not get a confident verdict
    Given a project that still has unresolved gaps
    When the advisor evaluates profitability
    Then it notes that the project is not ready in the reason
    And it does not present the margin as final
