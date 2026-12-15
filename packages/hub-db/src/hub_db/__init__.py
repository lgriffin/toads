"""Tables the hub needs that the analyzer never had (members, claims, audit, community, raid sheets, WCL keys, ...)."""

from hub_db.absences import MemberAbsence
from hub_db.assignments import AssignmentSheet
from hub_db.awards import MemberAward
from hub_db.bank import EVERY_DAY, BankGrant, BankGrantToken
from hub_db.bank_desk import BankItemRequest
from hub_db.community import (
    Application,
    ApplicationEvent,
    ApplicationNote,
    BotOutbox,
    CommunityId,
    CommunityPost,
    Highlight,
    InterviewPanelist,
    RecruitmentNeed,
    Spotlight,
)
from hub_db.comps import MemberSpec, RaidComp
from hub_db.credentials import (
    CredentialCipher,
    CredentialDecryptError,
    StoredWclCredentials,
    WclCredential,
    WclCredentialStatus,
)
from hub_db.gallery import GalleryPhoto, GalleryPhotoFile, LiveStream, PhotoOfTheWeek, TrustedChannel
from hub_db.logs import LogIndex, LogRaid
from hub_db.loot import LootItem, LootRecipient
from hub_db.models import (
    AnalyzerBadgePage,
    AnalyzerCharacterBuild,
    AnalyzerCharacterPage,
    AnalyzerHomePage,
    AnalyzerPerformancePage,
    AuditEntry,
    Base,
    CharacterClaim,
    ClaimStatus,
    MainSwapRequest,
    Member,
    MemberHomeLayout,
    NightHomePage,
    main_claim,
)
from hub_db.officer_board import NightLink, OfficerBoardCard
from hub_db.officer_grants import OfficerGrant
from hub_db.professions import GuildCrafter, MemberCraft, MemberProfession
from hub_db.raid_sheets import RaidSheetSnapshot
from hub_db.reference import ReferenceComparison, ReferenceJob, ReferenceLogin, ReferenceNight, ReferencePage
from hub_db.role_badges import DiscordRoleBadge
from hub_db.setup import DeclaredCharacter
from hub_db.sign_ins import SignIn
from hub_db.strategy import NightDoc, StrategyDoc

__all__ = [
    "EVERY_DAY",
    "AnalyzerBadgePage",
    "AnalyzerCharacterBuild",
    "AnalyzerCharacterPage",
    "AnalyzerHomePage",
    "AnalyzerPerformancePage",
    "Application",
    "ApplicationEvent",
    "ApplicationNote",
    "AssignmentSheet",
    "AuditEntry",
    "BankGrant",
    "BankGrantToken",
    "BankItemRequest",
    "Base",
    "BotOutbox",
    "CharacterClaim",
    "ClaimStatus",
    "CommunityId",
    "CommunityPost",
    "CredentialCipher",
    "CredentialDecryptError",
    "DeclaredCharacter",
    "DiscordRoleBadge",
    "GalleryPhoto",
    "GalleryPhotoFile",
    "GuildCrafter",
    "Highlight",
    "InterviewPanelist",
    "LiveStream",
    "LogIndex",
    "LogRaid",
    "LootItem",
    "LootRecipient",
    "MainSwapRequest",
    "Member",
    "MemberAbsence",
    "MemberAward",
    "MemberCraft",
    "MemberHomeLayout",
    "MemberProfession",
    "MemberSpec",
    "NightDoc",
    "NightHomePage",
    "NightLink",
    "OfficerBoardCard",
    "OfficerGrant",
    "PhotoOfTheWeek",
    "RaidComp",
    "RaidSheetSnapshot",
    "RecruitmentNeed",
    "ReferenceComparison",
    "ReferenceJob",
    "ReferenceLogin",
    "ReferenceNight",
    "ReferencePage",
    "SignIn",
    "Spotlight",
    "StoredWclCredentials",
    "StrategyDoc",
    "TrustedChannel",
    "WclCredential",
    "WclCredentialStatus",
    "main_claim",
]
