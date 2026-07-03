# PRIMARY SCENARIO — this is the capstone demo.
# A hand-drawn plan photographed on site turns into the full estimate package.

Feature: End-to-end estimate — from a napkin photo to a GO/NO-GO decision in minutes
  As a Chance Electro electrical-installation estimator standing on a building site
  I want one photo of a hand-drawn plan to produce the whole package
  So that what used to take 2-3 days of manual work takes about 15 minutes

  Background:
    Given the Chance Electro work price list (USD) is available to the agents
    And a cost model and a target margin are set in the sandbox

  Scenario: One napkin photo produces a proposal, an invoice, a shop order and a verdict
    Given a photo of a hand-drawn electrical plan of a 2-room apartment
    When the estimator submits the photo to the system
    And answers the analyst's gap-filling quiz
    Then the Project Analyst returns a structured project
    And the Document Factory returns a commercial proposal, an invoice and a shop order
    And the Profitability Advisor returns a margin analysis with a GO or NO-GO recommendation
    And the Document Factory and the Profitability Advisor run in parallel
    And the whole run completes without any manual estimation

  Scenario: The estimator can stop at the verdict before generating documents
    Given a photo of a hand-drawn electrical plan
    And the Project Analyst has returned a structured project
    When the Profitability Advisor recommends NO-GO
    Then the estimator is shown the reason and the price needed to reach the minimum margin
    And the estimator may decline before any documents are sent to the client
