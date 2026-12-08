
from app.models.research import ResearchPlan, ResearchQuestion


class ResearchPlanner:
    """Creates a structured research plan for a company."""

    def create_plan(
        self,
        company_name: str,
        website: str | None = None,
        country: str | None = None,
    ) -> ResearchPlan:

        company_name = company_name.strip()

        if not company_name:
            raise ValueError("Company name cannot be empty.")

        company_context = company_name

        if country:
            company_context += f" {country}"


        questions = [
            ResearchQuestion(
                section="overview",
                objective=(
                    "Identify the company's legal or commonly used name, "
                    "industry, headquarters, founding date, mission, "
                    "and current operating status."
                ),
                search_queries=[
                    f"{company_context} official company about us",
                    f"{company_name} company headquarters founded",
                ],
                priority=5,
                preferred_sources=[
                    "Official company website",
                    "Government company registries",
                    "Annual reports",
                ],
            ),

            ResearchQuestion(
                section="products_services",
                objective=(
                    "Identify the company's major products, services, "
                    "business segments, and target markets."
                ),
                search_queries=[
                    f"{company_name} official products services",
                    f"{company_name} product portfolio business segments",
                ],
                priority=5,
                preferred_sources=[
                    "Official product pages",
                    "Company annual reports",
                ],
            ),

            ResearchQuestion(
                section="business_model_customers",
                objective=(
                    "Determine how the company generates revenue, "
                    "its customer segments, pricing model, and "
                    "distribution channels."
                ),
                search_queries=[
                    f"{company_name} business model revenue customers",
                    f"{company_name} annual report revenue segments",
                ],
                priority=5,
                preferred_sources=[
                    "Annual reports",
                    "Investor relations",
                    "Official company publications",
                ],
            ),

            ResearchQuestion(
                section="founders_leadership",
                objective=(
                    "Identify the founders, current executives, "
                    "board members, and relevant leadership changes."
                ),
                search_queries=[
                    f"{company_name} founders leadership CEO executives",
                    f"{company_name} management team official",
                ],
                priority=4,
                preferred_sources=[
                    "Official leadership pages",
                    "Company filings",
                    "Credible business publications",
                ],
            ),

            ResearchQuestion(
                section="funding_financials",
                objective=(
                    "Find publicly available funding rounds, investors, "
                    "valuation disclosures, revenue, profitability, "
                    "and financial performance."
                ),
                search_queries=[
                    f"{company_name} funding investors valuation",
                    f"{company_name} financial results revenue profit",
                ],
                priority=4,
                preferred_sources=[
                    "Regulatory filings",
                    "Investor relations",
                    "Official funding announcements",
                ],
            ),

            ResearchQuestion(
                section="recent_news",
                objective=(
                    "Find significant company developments, "
                    "announcements, acquisitions, partnerships, "
                    "product launches, and controversies from "
                    "the last 12 months."
                ),
                search_queries=[
                    f"{company_name} latest news announcements",
                    f"{company_name} developments acquisitions partnerships",
                ],
                priority=4,
                recency_days=365,
                preferred_sources=[
                    "Official press releases",
                    "Reputable news organizations",
                ],
            ),

            ResearchQuestion(
                section="competitors",
                objective=(
                    "Identify direct and indirect competitors and "
                    "compare their products, markets, and positioning."
                ),
                search_queries=[
                    f"{company_name} main competitors",
                    f"{company_name} competitive landscape industry",
                ],
                priority=3,
                preferred_sources=[
                    "Industry research",
                    "Company filings",
                    "Credible business publications",
                ],
            ),

            ResearchQuestion(
                section="risks_red_flags",
                objective=(
                    "Investigate material legal, regulatory, financial, "
                    "operational, cybersecurity, reputational, and "
                    "governance risks. Distinguish allegations from "
                    "established findings."
                ),
                search_queries=[
                    f"{company_name} lawsuits regulatory investigations",
                    f"{company_name} risks controversies cybersecurity",
                    f"{company_name} annual report risk factors",
                ],
                priority=5,
                preferred_sources=[
                    "Regulatory authorities",
                    "Court documents",
                    "Company risk disclosures",
                    "Reputable investigative reporting",
                ],
            ),
        ]

        return ResearchPlan(
            company_name=company_name,
            company_website=website,
            country=country,
            questions=questions,
        )
