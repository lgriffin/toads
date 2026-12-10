# Seeded from the Toads Hub build spec's persona tables. Edit scenarios here, in the same PR as the code.
# @pending scenarios have no steps yet; add steps and drop @pending when the requirement is implemented.
Feature: HUB ME

  @ears_event_driven @member @phase_2_4 @pending
  Scenario: REQ-HUB-ME-001 When a raid analysis completes, the hub shall send each claimed character's owner a Discord DM with two headline numbers and a link, within 5 minutes

  @ears_ubiquitous @member @phase_2_3
  Scenario: REQ-HUB-ME-002 The /me page shall show a member's primary metric per raid against the guild median for the same role, never against all players
    Given a Wednesday raider signed in to the hub
    And they hold an approved claim on "Lilypad"
    When the worker publishes a character page where "Lilypad" healed 1100000 against a healer median of 1000000
    Then their raids show "Lilypad" healing 1100000 against the healer median of 1000000
    And a member without a claim on "Lilypad" sees no raids

  @ears_ubiquitous @member @phase_2_3 @pending
  Scenario: REQ-HUB-ME-003 Every chart on /me shall be legible without horizontal scrolling at 390 px width

  @ears_state_driven @member @phase_2_3
  Scenario: REQ-HUB-ME-004 While a member has fewer than three analysed raids, the /me page shall show a "building your history" state instead of trend lines
    Given the raids card on Me
    Then it draws trend lines only from 3 guild raids
    And below that it says the history is building

  @ears_optional @member @phase_2_3
  Scenario: REQ-HUB-ME-005 Where a member has more than one character with guild raids, the /me page shall let them switch between those characters' raids, and never to a character that is not theirs
    Given a Wednesday raider signed in to the hub
    And they hold an approved claim on "Lilypad"
    And they hold an approved claim on "Ribbit"
    When the worker publishes character pages for "Lilypad", "Ribbit" and "Bogwalker"
    Then they can switch between the raids of "Lilypad" and "Ribbit"
    And asking for "Bogwalker" shows "Lilypad" instead

  @ears_state_driven @member @phase_2_3
  Scenario: REQ-HUB-ME-006 While a member holds more than one approved character, the /me page shall open on their main and switch to any of their characters from one dropdown that names the main
    Given a Wednesday raider signed in to the hub
    And they hold an approved claim on "Ribbit"
    And they hold an approved claim on "Lilypad"
    When the worker publishes character pages for "Lilypad", "Ribbit" and "Bogwalker"
    Then their raids open on their main "Ribbit" with "Lilypad" after it
    And the raids card picks characters from a dropdown that names the main

  @ears_event_driven @member @phase_2_3
  Scenario: REQ-HUB-ME-007 When a trial or raider signs in before finishing the first sign-in setup, the hub shall take them to the setup page, where they name their main, specs, alts and professions, a character the guild's logs have not seen by its name and class
    Given a Wednesday raider in the Toads server who has never signed in
    When they sign in with Discord
    Then the hub sends them to the setup page
    When they name "Tadpole", a druid the guild's logs have not seen, as their main
    And they add the alt "Ribbit" from the guild's logs
    And they finish setup
    Then setup shows "Tadpole" as their main, waiting for its first logged raid, and "Ribbit" as an alt
    And signing in again takes them to their hub home
    And the setup page welcomes them to the Pond from Gally and the officers
    And the setup page asks for their specs and professions with the cards Me uses

  @ears_ubiquitous @member @phase_2_3
  Scenario: REQ-HUB-ME-008 Me shall be laid out in four parts a member can jump to (their raids, absences, characters with specs and professions, and badges and toads), and the static preview shall render the real Me and Officer console from sample data rather than pages of its own
    Given the Me page and the Officer console
    Then Me opens with a jump list to its four parts, in that order
    And the preview renders the real Me and Officer console, with no preview-only page of its own

  @ears_event_driven @member @phase_2_3
  Scenario: REQ-HUB-ME-009 When the worker's sync has run, the hub shall turn each character a member named by hand that the guild's logs now know into a claim, matching the name ignoring case, accents, spacing and any realm, and leaving a name that could mean two characters named
    Given a Wednesday raider who named "lily pad-Spineshatter" and "Hopscótch" by hand, neither in the guild's logs yet
    When "Lily Pad" and "Hopscotch" and "Höpscotch" appear in the guild's logs and the worker matches named characters
    Then the raider holds a pending claim on "Lily Pad", and "Hopscótch" stays named because it could be either

  @ears_event_driven @member @phase_2_3
  Scenario: REQ-HUB-ME-010 When any signed-in member, raid night role or not, presses "Match to raid logs" on a character they added by hand, the hub shall look for it in the guild's logs at once and claim it for them if it is there, so its raids and stats follow once the claim is approved, and shall say when the logs have not seen it yet
    Given a member with no raid night role who added the alt "Mossback" by hand
    When they press "Match to raid logs" before "Mossback" has raided with the guild
    Then the hub says the logs have not seen it yet and keeps it named
    When "Mossback" appears in the guild's logs and they press "Match to raid logs" again
    Then they hold a claim on "Mossback" waiting for the global officers
