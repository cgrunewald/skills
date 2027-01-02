class Tally < Formula
  desc "Add up the numbers in a text file"
  url "https://example.com/releases/v1.5.0/tally-1.5.0.tar.gz"
  sha256 "cd4cb4be483dd32da15118baec0cdf56b2a0dc0dc225f30ae3e1e2cf48d4da5c"

  def install
    bin.install "tally"
  end
end
