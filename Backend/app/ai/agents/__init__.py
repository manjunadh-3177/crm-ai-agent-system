"""The five CRM agents.

Agents decide and write text. They never send anything: ``app.ai.workflows`` runs them and
stops at an approval, and only ``app.services.delivery`` can contact a customer.
"""

LEAD_INTELLIGENCE = "LeadIntelligenceAgent"
OUTREACH = "OutreachAgent"
DEAL_COACH = "DealCoachAgent"
PROPOSAL = "ProposalAgent"
COMPLIANCE = "ComplianceAgent"

AGENT_NAMES = (LEAD_INTELLIGENCE, OUTREACH, DEAL_COACH, PROPOSAL, COMPLIANCE)

__all__ = ["AGENT_NAMES", "COMPLIANCE", "DEAL_COACH", "LEAD_INTELLIGENCE", "OUTREACH", "PROPOSAL"]
