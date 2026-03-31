#!/bin/bash
#
# Deploy Document MCP Server to AWS Lambda.
# Creates the Lambda + Function URL on first run; updates code on subsequent runs.
#
# Prerequisites:
#   - Python 3.12
#   - AWS CLI configured (export AWS_PROFILE=saml)
#

set -e

# Set AWS profile and disable SSL verification (per project rules)
export AWS_PROFILE="${AWS_PROFILE:-saml}"
export AWS_CA_BUNDLE=""
export PYTHONHTTPSVERIFY=0
export AWS_DEFAULT_REGION="${AWS_DEFAULT_REGION:-us-west-2}"

# AWS CLI command wrapper
aws_cmd() {
    aws "$@" --no-verify-ssl 2> >(grep -v "InsecureRequestWarning" >&2)
}

# Config
FUNCTION_NAME="document-mcp-server"
ROLE_NAME="document-mcp-lambda-role"
REGION="${AWS_DEFAULT_REGION:-us-west-2}"

# Verify authentication
echo "Checking AWS authentication..."
if ! aws_cmd sts get-caller-identity --query 'Account' --output text > /dev/null 2>&1; then
    echo "✗ ERROR: AWS CLI not authenticated"
    echo "   Please run: export AWS_PROFILE=saml"
    echo "   Then re-authenticate via Okta/SAML"
    exit 1
fi
echo "✓ AWS CLI authenticated"

ACCOUNT_ID=$(aws_cmd sts get-caller-identity --query 'Account' --output text)
echo "  Account: $ACCOUNT_ID"
echo ""

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Parse args
UPDATE_ONLY=false
if [[ "${1:-}" == "--update" ]] || [[ "${1:-}" == "-u" ]]; then
    UPDATE_ONLY=true
fi

# Package Lambda
echo "Packaging Lambda..."
rm -rf package document-mcp.zip
mkdir -p package
cp handler.py ./package/
cp -r documents ./package/
cd package && zip -r ../document-mcp.zip . -x "*.pyc" -x "__pycache__/*" > /dev/null && cd ..
echo "✓ Package created: document-mcp.zip"
echo ""

if [[ "$UPDATE_ONLY" == true ]]; then
    # Update existing Lambda
    echo "Updating Lambda function code..."
    aws_cmd lambda update-function-code \
        --function-name "$FUNCTION_NAME" \
        --zip-file fileb://document-mcp.zip \
        --region "$REGION"
    echo "✓ Lambda updated"
else
    # Full deploy: create role, function, function URL
    ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}"

    # Check if Lambda already exists
    if aws_cmd lambda get-function --function-name "$FUNCTION_NAME" --region "$REGION" > /dev/null 2>&1; then
        echo "Lambda $FUNCTION_NAME already exists. Updating code and config..."
        aws_cmd lambda update-function-code \
            --function-name "$FUNCTION_NAME" \
            --zip-file fileb://document-mcp.zip \
            --region "$REGION"
        echo "  Waiting for code update to complete..."
        aws_cmd lambda wait function-updated --function-name "$FUNCTION_NAME" --region "$REGION"
        aws_cmd lambda update-function-configuration \
            --function-name "$FUNCTION_NAME" \
            --timeout 30 \
            --memory-size 256 \
            --region "$REGION" \
            > /dev/null
        echo "✓ Lambda updated"
        # Ensure Function URL exists
        if ! aws_cmd lambda get-function-url-config --function-name "$FUNCTION_NAME" --region "$REGION" > /dev/null 2>&1; then
            echo "Creating Function URL..."
            aws_cmd lambda create-function-url-config \
                --function-name "$FUNCTION_NAME" \
                --auth-type NONE \
                --cors '{"AllowOrigins":["*"],"AllowMethods":["POST"],"AllowHeaders":["x-api-key","content-type"]}' \
                --region "$REGION"
            aws_cmd lambda add-permission \
                --function-name "$FUNCTION_NAME" \
                --statement-id FunctionURLAllowPublicAccess \
                --action lambda:InvokeFunctionUrl \
                --principal "*" \
                --function-url-auth-type NONE \
                --region "$REGION" \
                2>/dev/null || true
        fi
    else
        # Create IAM role
        echo "Creating IAM role..."
        TRUST_POLICY='{
            "Version": "2012-10-17",
            "Statement": [{
                "Effect": "Allow",
                "Principal": {"Service": "lambda.amazonaws.com"},
                "Action": "sts:AssumeRole"
            }]
        }'
        aws_cmd iam create-role \
            --role-name "$ROLE_NAME" \
            --assume-role-policy-document "$TRUST_POLICY" \
            --description "Role for Document MCP Lambda" \
            2>/dev/null || true
        aws_cmd iam attach-role-policy \
            --role-name "$ROLE_NAME" \
            --policy-arn "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
        echo "  Waiting for role to propagate..."
        sleep 10

        # Create Lambda
        echo "Creating Lambda function..."
        aws_cmd lambda create-function \
            --function-name "$FUNCTION_NAME" \
            --runtime python3.12 \
            --role "$ROLE_ARN" \
            --handler handler.lambda_handler \
            --zip-file fileb://document-mcp.zip \
            --timeout 30 \
            --memory-size 256 \
            --region "$REGION"

        # Add Function URL
        echo "Creating Function URL..."
        aws_cmd lambda create-function-url-config \
            --function-name "$FUNCTION_NAME" \
            --auth-type NONE \
            --cors '{"AllowOrigins":["*"],"AllowMethods":["POST"],"AllowHeaders":["x-api-key","content-type"]}' \
            --region "$REGION"

        # Allow public invocation
        echo "Adding public invoke permission..."
        aws_cmd lambda add-permission \
            --function-name "$FUNCTION_NAME" \
            --statement-id FunctionURLAllowPublicAccess \
            --action lambda:InvokeFunctionUrl \
            --principal "*" \
            --function-url-auth-type NONE \
            --region "$REGION" \
            2>/dev/null || true
    fi
fi

# Print Function URL
echo ""
echo "Function URL:"
aws_cmd lambda get-function-url-config \
    --function-name "$FUNCTION_NAME" \
    --region "$REGION" \
    --query 'FunctionUrl' \
    --output text
echo ""
echo "Sigma config: URL = (above)"
