# Absences (docs/absences.md): a raid day's trials and raiders say which raid nights they will miss on their Me page,
# with a note for each, and that raid day's officers see the team's upcoming absences in one place.
Feature: HUB ABSENCE

  @ears_event_driven @member @phase_2_7
  Scenario: REQ-HUB-ABSENCE-001 When a raider reports an absence from their raid day's team, the hub shall list it among their absences with the raid nights it covers and show it to that raid day's officers on each of those nights
    Given today is "2026-10-19"
    And a Wednesday raider "Hopscotch"
    And a Wednesday officer
    When the raider reports an absence from Wednesday from "2026-10-28" to "2026-11-04" saying "Half-term holiday"
    Then the raider's absences cover the nights "2026-10-28, 2026-11-04"
    And the Wednesday officer sees "Hopscotch" away on "2026-10-28" and "2026-11-04" saying "Half-term holiday"
    And the Wednesday officer sees nobody away on "2026-10-21"

  @ears_unwanted_behavior @member @phase_2_7
  Scenario: REQ-HUB-ABSENCE-002 If a member reports an absence from a raid day's team they hold no trial, raider or officer role on, then the hub shall refuse it and store nothing
    Given today is "2026-10-19"
    And a Wednesday raider "Hopscotch"
    When the raider reports an absence from Sunday from "2026-10-25" to "2026-10-25" saying "Away"
    Then the request is refused as forbidden
    And no absence is stored

  @ears_unwanted_behavior @raid_leader @phase_2_7
  Scenario: REQ-HUB-ABSENCE-003 If a raider, or an officer of another raid day, asks for a raid day's absences, then the hub shall refuse it; a global officer shall see every raid day's
    Given today is "2026-10-19"
    And a Wednesday raider "Hopscotch"
    And a Sunday officer
    And a global officer
    Then the raider is refused Wednesday's absences
    And the Sunday officer is refused Wednesday's absences
    And the global officer sees Wednesday's and Sunday's absences

  @ears_unwanted_behavior @member @phase_2_7
  Scenario: REQ-HUB-ABSENCE-004 If an absence starts before today, ends before it starts, holds no raid night of that team, or overlaps one the member already reported, then the hub shall refuse it
    Given today is "2026-10-19"
    And a Wednesday raider "Hopscotch"
    When the raider reports an absence from Wednesday from "2026-10-28" to "2026-10-28" saying "Dentist"
    Then reporting Wednesday from "2026-10-14" to "2026-10-21" is refused as invalid
    And reporting Wednesday from "2026-10-30" to "2026-10-29" is refused as invalid
    And reporting Wednesday from "2026-10-22" to "2026-10-26" is refused as invalid
    And reporting Wednesday from "2026-10-27" to "2026-11-04" is refused as a conflict

  @ears_event_driven @member @phase_2_7
  Scenario: REQ-HUB-ABSENCE-005 When a member cancels their own absence, the hub shall remove it from their list and the officers' view; another member's cancel shall find nothing
    Given today is "2026-10-19"
    And a Wednesday raider "Hopscotch"
    And a Wednesday officer
    When the raider reports an absence from Wednesday from "2026-10-21" to "2026-10-21" saying "Late shift"
    Then the Wednesday officer cannot cancel it
    When the raider cancels it
    Then the raider has no absences
    And the Wednesday officer sees nobody away on "2026-10-21"

  @ears_event_driven @member @phase_2_7
  Scenario: REQ-HUB-ABSENCE-006 When a member changes the dates or note of their own absence, the hub shall show the change to that raid day's officers; another member's change shall find nothing, and an absence without a note shall be refused
    Given today is "2026-10-19"
    And a Wednesday raider "Hopscotch"
    And a Wednesday officer
    When the raider reports an absence from Wednesday from "2026-10-21" to "2026-10-21" saying "Late shift"
    Then the Wednesday officer cannot change it
    And changing it without a note is refused as invalid
    And reporting without a note is refused as invalid
    When the raider changes it to "2026-10-28" to "2026-10-28" saying "Moved shift"
    Then the Wednesday officer sees nobody away on "2026-10-21"
    And the Wednesday officer sees "Hopscotch" away on "2026-10-28" and "2026-10-28" saying "Moved shift"

  @ears_event_driven @raid_leader @phase_2_7
  Scenario: REQ-HUB-ABSENCE-007 When a raid night's officer sends its absences to that night's Raid-Helper event, the hub shall give each member with an absence that night who has not answered the event an Absence sign-up, and change no sign-up anyone made, including an absent member's own; checking first and sending again shall change nothing
    Given today is "2026-10-19"
    And a Wednesday raider "Hopscotch"
    And a Wednesday officer
    And the raider reports an absence from Wednesday from "2026-10-21" to "2026-10-21" saying "Late shift"
    And a Wednesday raider "Ribbit" with an absence on "2026-10-21"
    And a Wednesday raider "Croak" with no absence
    And a Raid-Helper event on "2026-10-21" where Ribbit is signed up as "Tank" and Croak as "Melee"
    When the Wednesday officer checks the event
    Then the check plans to add "Hopscotch" and leave "Ribbit" as "Tank"
    And Raid-Helper has not been changed
    When the Wednesday officer sends the absences to the event
    Then Raid-Helper shows Hopscotch as "Absence", Ribbit as "Tank" and Croak as "Melee"
    When the Wednesday officer sends the absences to the event
    Then every sign-off is unchanged

  @ears_unwanted_behavior @raid_leader @phase_2_7
  Scenario: REQ-HUB-ABSENCE-008 If the Raid-Helper event is not on one of the team's raid nights, is on another Discord server, has already happened, or Raid-Helper is not connected, or the caller is not that night's officer, then the hub shall refuse and sign nobody off; a sign-up Raid-Helper turns down shall be reported without stopping the rest
    Given today is "2026-10-19"
    And a Wednesday raider "Hopscotch"
    And a Wednesday officer
    And a Sunday officer
    And the raider reports an absence from Wednesday from "2026-10-21" to "2026-10-21" saying "Late shift"
    Then sending to an event on "2026-10-22" is refused as invalid
    And sending to an event on "2026-10-14" is refused as invalid
    And sending to an event on another Discord server is refused as invalid
    And sending to an event Raid-Helper does not have is refused as missing
    And the raider and the Sunday officer are refused Wednesday's sending
    And Raid-Helper has not been changed
    When Raid-Helper turns down Hopscotch's sign-up
    Then sending reports Hopscotch's sign-off as failed with Raid-Helper's reason
    When Raid-Helper is not connected
    Then sending is refused as not connected

  @ears_event_driven @raid_leader @phase_2_7
  Scenario: REQ-HUB-ABSENCE-009 When a raid night's officer adds an absence for a member of that night's team, the hub shall keep it as that member's own, named as added by that officer, for the member to change or cancel; a raider, another night's officer, or a member not on the team shall be refused
    Given today is "2026-10-19"
    And a Wednesday raider "Hopscotch"
    And a Wednesday officer
    And a Sunday officer
    When the Wednesday officer adds an absence for the raider on "2026-10-21" saying "Told me in Discord"
    Then the raider's absences cover the nights "2026-10-21"
    And the absence is shown as added by the Wednesday officer
    And the Wednesday officer sees "Hopscotch" away on "2026-10-21" and "2026-10-21" saying "Told me in Discord"
    And the raider, the Sunday officer and a member off the team cannot add one for the raider
    When the raider cancels it
    Then the raider has no absences
