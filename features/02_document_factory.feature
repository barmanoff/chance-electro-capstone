# Agent 2 of 3 — fans one structured project out into three documents.

Feature: Document Factory — generate the client and procurement documents
  As a Chance Electro estimator
  I want one structured project to become a proposal, an invoice and a shop order
  So that I can offer the client a price and order the materials in one step

  Background:
    Given a structured project received from the Project Analyst
    And the Chance Electro work price list (USD) is available as a tool

  Scenario: Generate a commercial proposal for the client
    When the Document Factory builds the commercial proposal
    Then the proposal prices each work operation as quantity times its unit price
    And every price comes from the Chance Electro work price list in USD
    And the proposal total is the sum of the work lines
    And it is addressed to the client, not to the supplier

  Scenario: Generate an invoice for payment
    When the Document Factory builds the invoice
    Then the invoice carries the Chance Electro payment requisites
    And the invoice total equals the commercial proposal total in USD

  Scenario: Generate a shop order for the pass-through materials
    When the Document Factory builds the shop order
    Then the shop order lists the materials with quantities only
    And it carries no prices, because materials are client-supplied
    And it does not include work operations

  Scenario: Work prices come from the price list and are never invented
    Given the price list has no entry for a requested work operation
    When the Document Factory tries to price that operation
    Then it flags the operation as "price missing"
    And it does not guess a price
    And it does not silently drop the operation from the documents
