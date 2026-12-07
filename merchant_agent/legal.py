"""UK-centred legal and cross-border risk assessment.

This module encodes a conservative *checklist*, not legal advice. It exists so
the agents cannot quietly publish or fulfil a cross-border order without
surfacing the UK baseline (VAT, consumer cancellation, UK GDPR, product safety)
and destination obligations (customs, importer of record, CE/UKCA, GPSR, EPR,
sanctions, data-transfer safeguards).

Every live deployment must have the checklist reviewed by qualified counsel and
keep it current as UK/EU/destination rules change.
"""

from __future__ import annotations

from dataclasses import dataclass

from .config import Settings
from .schemas import LegalAssessment

HOME_FALLBACK = "GB"
SANCTIONED = {"RU", "BY", "IR", "KP", "SY"}
EU_COUNTRIES = {
    "AT",
    "BE",
    "BG",
    "HR",
    "CY",
    "CZ",
    "DK",
    "EE",
    "FI",
    "FR",
    "DE",
    "GR",
    "HU",
    "IE",
    "IT",
    "LV",
    "LT",
    "LU",
    "MT",
    "NL",
    "PL",
    "PT",
    "RO",
    "SK",
    "SI",
    "ES",
    "SE",
}
EEA_COUNTRIES = EU_COUNTRIES | {"IS", "LI", "NO"}

HIGH_RISK_CATEGORIES = {
    "aerosols",
    "batteries",
    "chemicals",
    "cosmetics",
    "drones",
    "food",
    "fragrance",
    "medical-devices",
    "perishables",
    "toys",
    "weapons",
}

BLOCKED_CATEGORIES = {"weapons", "perishables", "prescription", "hazmat"}


@dataclass(frozen=True)
class JurisdictionProfile:
    name: str
    vat_note: str
    cancellation_days: int
    responsible_person_required: bool
    data_protection_note: str


UK = JurisdictionProfile(
    name="United Kingdom",
    vat_note="UK VAT at the applicable rate; consumer prices are normally VAT-inclusive",
    cancellation_days=14,
    responsible_person_required=False,
    data_protection_note="UK GDPR and the Data Protection Act 2018; ICO registration where required",
)

EU = JurisdictionProfile(
    name="European Union",
    vat_note="Destination EU VAT via IOSS/OSS or local registration; import VAT at the border",
    cancellation_days=14,
    responsible_person_required=True,
    data_protection_note="EU GDPR; UK-EU adequacy decision or SCCs for transfers",
)

US = JurisdictionProfile(
    name="United States",
    vat_note="US state/local sales tax and marketplace-facilitator rules; economic-nexus thresholds",
    cancellation_days=0,
    responsible_person_required=False,
    data_protection_note="US state privacy laws; contractual safeguards for UK data transfers",
)

GENERIC = JurisdictionProfile(
    name="International",
    vat_note="Destination indirect tax, import VAT and duty apply",
    cancellation_days=0,
    responsible_person_required=False,
    data_protection_note="Confirm transfer mechanism and local privacy rights with counsel",
)

PROFILES: dict[str, JurisdictionProfile] = {
    "GB": UK,
    "US": US,
    "CA": JurisdictionProfile(
        "Canada",
        "GST/HST/PST as applicable; import duty at the border",
        0,
        False,
        "PIPEDA and provincial privacy law; contractual safeguards",
    ),
    "AU": JurisdictionProfile(
        "Australia",
        "GST on low-value imported goods; import duty where applicable",
        0,
        False,
        "Privacy Act 1988 and Australian Privacy Principles",
    ),
    "JP": JurisdictionProfile(
        "Japan",
        "Consumption tax and import duty; IOR required",
        0,
        False,
        "APPI; cross-border transfer safeguards",
    ),
    "BR": JurisdictionProfile(
        "Brazil",
        "Import duty, ICMS and federal taxes; importer registration",
        0,
        False,
        "LGPD; international transfer safeguards",
    ),
    "MX": JurisdictionProfile(
        "Mexico",
        "Import duty, IVA and customs brokerage",
        0,
        False,
        "LFPDPPP; transfer safeguards",
    ),
    "CN": JurisdictionProfile(
        "China",
        "Chinese VAT/export tax treatment; destination import VAT and duty apply",
        0,
        False,
        "PIPL and cross-border transfer safeguards",
    ),
}


def normalize(country: str | None) -> str:
    value = (country or HOME_FALLBACK).strip().upper()
    if value == "UK":
        return "GB"
    return value


def _profile(country: str) -> JurisdictionProfile:
    if country in EU_COUNTRIES:
        return EU
    if country in EEA_COUNTRIES:
        return JurisdictionProfile(
            "EEA",
            "Destination EEA VAT and import duty",
            14,
            True,
            "EU/EEA GDPR and adequacy/SCC safeguards",
        )
    return PROFILES.get(country, GENERIC)


def _category_requirements(category: str, country: str) -> list[str]:
    category = category.strip().lower()
    requirements: list[str] = []
    uk = country == "GB"
    us = country == "US"

    if category in {"electronics", "gaming"}:
        requirements.append(
            "UKCA marking and electrical safety compliance (or CE for EU/NI)"
            if uk
            else "Destination electrical-safety marking and certification"
        )
        requirements.append("WEEE producer registration and e-waste take-back obligations")
        requirements.append("RoHS/UK RoHS restricted-substance compliance")
        if us:
            requirements.append("FCC equipment authorization and UL/CPSC safety evidence where applicable")
    elif category == "apparel":
        requirements.append("Textile fibre-composition and care labelling")
        requirements.append("UK REACH/EU REACH and azo-dye/pH restrictions")
    elif category == "home":
        requirements.append("General Product Safety Regulations and traceability")
        requirements.append("Packaging EPR registration and recycling labelling")
    elif category == "drones":
        requirements.append("CAA operator ID and remote-ID compliance")
        requirements.append("Destination aviation/radio approval (e.g. FAA for the US)")
    elif category in {"toys", "games"}:
        requirements.append("Toy safety testing (EN 71/UKCA or CE) and age warnings")
    elif category in {"fragrance", "cosmetics"}:
        requirements.append("UK SCPN or EU CPNP notification and a responsible person")
        requirements.append("CLP labelling, allergen disclosure and cosmetic safety report")
    elif category == "batteries":
        requirements.append("Battery producer registration and separate collection obligations")
        requirements.append("UN 38.3 transport testing and dangerous-goods documentation")
    elif category == "food":
        requirements.append("FSA/FDA registration, labelling and shelf-life controls")
    elif category == "medical-devices":
        requirements.append("MHRA/FDA device registration and clinical evidence")
    return requirements


class LegalChecker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.home = normalize(settings.home_jurisdiction)

    def assess(
        self,
        category: str,
        destination_country: str,
        *,
        origin_country: str = "GB",
        brand_gated: bool = False,
    ) -> LegalAssessment:
        country = normalize(destination_country)
        origin = normalize(origin_country)
        profile = _profile(country)
        category_key = (category or "unknown").strip().lower()
        cross_border = country != self.home
        imports_from_abroad = origin != country

        if not self.settings.legal_checks_enabled:
            return LegalAssessment(
                origin_jurisdiction=self.home,
                destination_jurisdiction=country,
                destination_name=profile.name,
                status="Cleared",
                cross_border=cross_border,
                customs_required=False,
                consumer_cancellation_days=0,
                responsible_person_required=False,
                requirements=[],
                notes=["Legal checks are disabled in configuration; re-enable before live trading."],
            )

        requirements: list[str] = [profile.vat_note]
        notes: list[str] = [
            "Structured compliance checklist only; confirm with qualified UK and "
            "destination counsel before trading."
        ]

        if country in SANCTIONED:
            return LegalAssessment(
                origin_jurisdiction=self.home,
                destination_jurisdiction=country,
                destination_name=profile.name,
                status="Blocked",
                cross_border=True,
                customs_required=True,
                consumer_cancellation_days=0,
                responsible_person_required=False,
                requirements=["UK and destination sanctions/export-control screening"],
                notes=[
                    *notes,
                    f"{country} is on this project's denied-destination list. Do not list, "
                    "sell, fulfil, or ship until sanctions advice clears the transaction.",
                ],
            )

        if category_key in BLOCKED_CATEGORIES:
            notes.append(f"Category '{category_key}' is blocked by the legal baseline.")
            return LegalAssessment(
                origin_jurisdiction=self.home,
                destination_jurisdiction=country,
                destination_name=profile.name,
                status="Blocked",
                cross_border=cross_border,
                customs_required=cross_border or imports_from_abroad,
                consumer_cancellation_days=profile.cancellation_days,
                responsible_person_required=profile.responsible_person_required,
                requirements=requirements,
                notes=notes,
            )

        if cross_border and not self.settings.allow_cross_border_sales:
            notes.append("Cross-border sales are disabled by configuration.")
            return LegalAssessment(
                origin_jurisdiction=self.home,
                destination_jurisdiction=country,
                destination_name=profile.name,
                status="Blocked",
                cross_border=True,
                customs_required=True,
                consumer_cancellation_days=profile.cancellation_days,
                responsible_person_required=profile.responsible_person_required,
                requirements=requirements,
                notes=notes,
            )

        if imports_from_abroad:
            requirements.extend(
                [
                    f"Import declaration from {origin} into {country} (UK CDS or destination customs)",
                    "Import VAT/duty, commodity code and origin evidence",
                    "Carrier/broker instruction and DDP/DAP responsibility agreed before dispatch",
                ]
            )
            if origin == "CN":
                requirements.append(
                    "Chinese source-market export documentation and supplier/product-safety evidence"
                )
                notes.append(
                    "Chinese source market: verify export controls, product safety and origin "
                    "documentation before purchasing or shipping."
                )
            notes.append(
                f"Source goods originate in {origin}; import formalities apply even when the "
                f"destination is {country}."
            )

        if self.home == "GB":
            requirements.append(
                "UK VAT registration/accounting and correct goods/services classification"
            )
            requirements.append(
                "Consumer Contracts Regulations 2013: 14-day distance-selling cancellation "
                "right where applicable"
            )
            requirements.append(
                "UK GDPR/DPA 2018 lawful basis, retention limits and subject-rights process"
            )
            requirements.append(
                "Product safety, traceability and UK responsible-person duties where applicable"
            )

        if cross_border:
            requirements.extend(
                [
                    "UK EORI plus destination importer-of-record/EORI where required",
                    "Customs declaration, commodity code and rules-of-origin evidence",
                    "Agreed Incoterms (DDP/DAP) with duties, import VAT and brokerage allocated",
                    "Sanctions, dual-use and export-control screening before shipment",
                    "Destination consumer, product-safety and labelling rules",
                ]
            )
            if country in EEA_COUNTRIES:
                requirements.extend(
                    [
                        "EU General Product Safety Regulation (GPSR) EU responsible person "
                        "and traceability",
                        "CE marking and EU declaration of conformity where applicable",
                        "EU VAT IOSS/OSS or local registration; import VAT handling",
                        "EU EPR/WEEE/packaging and battery producer registrations",
                        "EU GDPR transfer safeguards (adequacy or SCCs) and EU consumer rights",
                    ]
                )
            elif country == "US":
                requirements.extend(
                    [
                        "US importer of record and CBP customs entry",
                        "State sales-tax nexus and marketplace-facilitator review",
                        "CPSC/FCC/FDA requirements for the product category",
                        "No UK 14-day cancellation right; destination marketplace returns apply",
                        "US state privacy obligations and UK-to-US transfer safeguards",
                    ]
                )
            else:
                requirements.append(
                    "Destination consumer, tax and data-protection advice before launch"
                )

        requirements.extend(_category_requirements(category_key, country))
        if brand_gated:
            notes.append(
                "Brand gating/resale authorization must be verified on the destination "
                "marketplace before publication."
            )
        if category_key in HIGH_RISK_CATEGORIES:
            notes.append(
                f"'{category_key}' is a regulated/high-risk category and needs documented "
                "evidence before listing."
            )

        requires_review = (
            cross_border
            or imports_from_abroad
            or country not in PROFILES
            or category_key in HIGH_RISK_CATEGORIES
            or brand_gated
        )
        return LegalAssessment(
            origin_jurisdiction=self.home,
            destination_jurisdiction=country,
            destination_name=profile.name,
            status="Requires Review" if requires_review else "Cleared",
            cross_border=cross_border,
            customs_required=cross_border or imports_from_abroad,
            consumer_cancellation_days=profile.cancellation_days,
            responsible_person_required=profile.responsible_person_required
            or category_key in HIGH_RISK_CATEGORIES,
            requirements=_dedupe(requirements),
            notes=_dedupe(notes),
        )


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def format_legal_summary(assessment: LegalAssessment) -> str:
    """Compact CLI summary used in run reports."""
    tax = (
        f", {assessment.consumer_cancellation_days}-day cancellation"
        if assessment.consumer_cancellation_days
        else ""
    )
    return (
        f"{assessment.origin_jurisdiction}->{assessment.destination_jurisdiction} "
        f"({assessment.destination_name}): {assessment.status}, "
        f"{'customs required' if assessment.customs_required else 'domestic'}{tax}"
    )

