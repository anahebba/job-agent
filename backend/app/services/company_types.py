"""
Best-effort company type lookup. Job APIs don't say whether a company is a product company,
MNC or IT-services firm, so we use a small hand-maintained list. Unknown companies get None
(neutral score, never filtered out). Add companies you care about to these lists.
"""
import re

SERVICE = [
    "tcs", "tata consultancy", "infosys", "wipro", "hcl", "tech mahindra", "cognizant", "accenture", "capgemini",
    "ltimindtree", "mindtree", "mphasis", "hexaware", "coforge", "zensar", "birlasoft", "persistent systems",
    "l&t technology", "kpit", "cyient", "sonata software", "ust global", "virtusa", "ntt data", "deloitte",
    "kpmg", "pwc", "genpact",
]
PRODUCT = [
    "flipkart", "swiggy", "zomato", "razorpay", "phonepe", "cred", "meesho", "zepto", "groww", "zerodha",
    "freshworks", "zoho", "atlassian", "intuit", "adobe", "salesforce", "microsoft", "google", "amazon", "uber",
    "walmart", "oracle", "sap", "vmware", "nutanix", "rubrik", "postman", "browserstack", "chargebee", "paytm",
    "dream11", "sharechat", "inmobi", "myntra", "nykaa", "urban company", "cleartrip", "makemytrip", "juspay",
    "cars24", "spinny", "udaan", "licious", "unacademy", "upgrad", "sprinklr", "druva", "icertis", "darwinbox",
    "leadsquared", "hasura", "whatfix", "mindtickle", "innovaccer", "zeta", "perfios", "clevertap", "moengage",
    "webengage", "gupshup", "linkedin", "netflix", "apple", "paypal", "visa", "mastercard", "stripe", "servicenow",
    "workday", "thoughtspot", "databricks", "snowflake", "confluent", "mongodb", "gitlab", "github", "cisco",
    "intel", "qualcomm", "nvidia", "samsung",
]
MNC = [
    "goldman sachs", "jpmorgan", "jp morgan", "morgan stanley", "deutsche bank", "barclays", "hsbc", "citi",
    "wells fargo", "american express", "standard chartered", "ubs", "bny mellon", "state street", "fidelity",
    "target", "lowe's", "tesco", "shell", "siemens", "bosch", "philips", "honeywell", "schneider", "ericsson",
    "nokia", "ibm", "dell", "hewlett", "thomson reuters", "lseg", "nasdaq",
]


def company_type(name: str | None) -> str | None:
    if not name:
        return None
    n = name.lower()
    # service firms checked first so e.g. "Accenture" is never treated as a product company
    for kind, names in (("Service", SERVICE), ("Product", PRODUCT), ("MNC", MNC)):
        for c in names:
            if re.search(rf"(?<![a-z]){re.escape(c)}(?![a-z])", n):
                return kind
    return None
