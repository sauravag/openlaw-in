"""What a statute passage cites: its government page, or Vaquill's hosted copy.

Every MCA notification in the corpus carried a bare id (`"14300"`) as its
`source_url`, which passed the old non-blank check, so 46,480 passages were
retrievable with a "link" that went nowhere. Regulator instruments with no
government URL at all were left out entirely (137,441 provisions). Both now
cite the copy Vaquill hosts, marked unofficial so a reader is never told a
private mirror is the government's own page.
"""

from __future__ import annotations

import pytest

from openlaw.index.validation import CitationUrl, citation_url, has_source_url

HOSTED = "https://acts-india.vaquill.ai/REG_MCA_mcanotifications14300gsr259e/act.pdf"


class TestCitationUrl:
    def test_a_government_url_is_cited_as_official(self) -> None:
        url = "https://www.indiacode.nic.in/handle/123456789/15072?view_type=browse"
        assert citation_url({"source_url": url, "pdf_url": HOSTED}) == CitationUrl(url, official=True)

    def test_a_bare_id_falls_back_to_the_hosted_copy_as_unofficial(self) -> None:
        # Verbatim shape of every MCA payload in acts_india_v1.
        assert citation_url({"source_url": "14300", "pdf_url": HOSTED}) == CitationUrl(HOSTED, official=False)

    def test_no_source_url_at_all_falls_back_to_the_hosted_copy(self) -> None:
        assert citation_url({"source_url": "", "pdf_url": HOSTED}) == CitationUrl(HOSTED, official=False)

    def test_nothing_citable_is_none(self) -> None:
        assert citation_url({"source_url": "14300"}) is None
        assert citation_url({}) is None

    @pytest.mark.parametrize(
        "pdf_url",
        [
            "http://acts-india.vaquill.ai/X/act.pdf",  # not https
            "https://evil.example/X/act.pdf",  # not Vaquill's host
            "https://acts-india.vaquill.ai.evil.example/X/act.pdf",  # suffix trick
            "javascript:alert(1)",
        ],
    )
    def test_only_vaquills_own_https_host_is_trusted_as_a_copy(self, pdf_url: str) -> None:
        assert citation_url({"source_url": "", "pdf_url": pdf_url}) is None

    @pytest.mark.parametrize("bad", ["javascript:alert(1)", "ftp://x.gov.in/a", "//indiacode.nic.in/x", "indiacode.nic.in/x"])
    def test_a_source_url_that_is_not_http_is_not_official(self, bad: str) -> None:
        assert citation_url({"source_url": bad}) is None


class TestHasSourceUrl:
    def test_a_bare_id_is_no_longer_citable_on_its_own(self) -> None:
        assert not has_source_url({"source_url": "14300"})

    def test_a_hosted_copy_makes_a_provision_citable(self) -> None:
        assert has_source_url({"source_url": "", "pdf_url": HOSTED})
