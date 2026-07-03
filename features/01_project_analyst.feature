# Agent 1 of 3 — the single entry point. Turns any raw input into one structured project.

Feature: Project Analyst — turn any object description into one structured project
  As a Chance Electro estimator
  I want the analyst to read any input and ask me only about real gaps
  So that the downstream agents always receive complete, normalized data

  Background:
    Given the analyst agent is ready to receive an object description

  # PRIMARY input mode for the demo — a photographed hand-drawn plan.
  Scenario: A hand-drawn napkin sketch becomes a structured project
    Given a photo of a hand-drawn electrical plan of a 2-room apartment
    When the analyst reads the photo
    Then it extracts each room and its electrical points
    And it counts sockets, switches and light points
    And it identifies the distribution panel
    And it estimates the cable run per room
    And it returns a structured project with a materials list and a work list

  Scenario: The analyst asks only about information it cannot see
    Given a napkin sketch that does not show ceiling height or wall material
    When the analyst has extracted everything visible on the photo
    Then it asks a short gap-filling quiz containing only the missing fields
    And the quiz asks for the ceiling height
    And the quiz asks for the wall material
    And the quiz does not ask about anything already drawn on the sketch

  Scenario: Answering the quiz closes every gap
    Given the analyst has asked a gap-filling quiz
    When the estimator answers ceiling height "2.7 m" and wall material "brick"
    Then the structured project contains no unresolved gaps
    And the project is marked ready for the Document Factory and the Profitability Advisor

  Scenario Outline: Every supported input mode yields the same structured project
    Given an object description provided as <input_mode>
    When the analyst reads it
    Then it produces a structured project of the same shape
    And it hands the project to the next agents

    Examples:
      | input_mode        |
      | a napkin photo    |
      | a project PDF     |
      | a voice recording |
      | a text message    |

  Scenario: An unreadable photo is rejected, not guessed
    Given a photo that is too blurry to read
    When the analyst tries to read it
    Then it reports that the plan could not be read
    And it asks for a clearer photo or another input mode
    And it does not invent rooms or points
