MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="==MYBOUNDARY=="

--==MYBOUNDARY==
Content-Type: text/x-shellscript; charset="us-ascii"

#!/bin/bash
set -o xtrace

# EKS Node Bootstrap Script
#
# IMPORTANT: This file MUST be in MIME multipart format for EKS.
# The MIME-Version header MUST be the first line - comments before it will break parsing.
# AWS EKS requires user data scripts to follow the MIME multipart specification.
#
# Format structure:
# 1. MIME-Version header (FIRST LINE - no comments before it!)
# 2. Content-Type with boundary delimiter
# 3. Each section separated by --BOUNDARY markers
# 4. Content-Type for each section
# 5. Actual script content (comments allowed here inside the script section)
# 6. Closing --BOUNDARY-- marker
#
# See: https://docs.aws.amazon.com/eks/latest/userguide/launch-templates.html

# Bootstrap the node to join the EKS cluster
# This calls the EKS-optimized AMI bootstrap script with cluster configuration
/etc/eks/bootstrap.sh ${cluster_name} ${bootstrap_extra_args}

--==MYBOUNDARY==--
