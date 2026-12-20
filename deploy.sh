#!/usr/bin/env bash
set -euo pipefail
REGION=${REGION:-us-east-1}
BUCKET=${BUCKET:?set BUCKET to a globally unique name}
MODEL=${BEDROCK_MODEL_ID:-amazon.nova-lite-v1:0}
FN=andaaz-se
ROLE=andaaz-se-role
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)

if [ "$REGION" = "us-east-1" ]; then
  aws s3api create-bucket --bucket "$BUCKET" --region "$REGION"
else
  aws s3api create-bucket --bucket "$BUCKET" --region "$REGION" --create-bucket-configuration LocationConstraint="$REGION"
fi

cat > cors.json <<'EOF'
{
  "CORSRules": [
    {
      "AllowedOrigins": ["*"],
      "AllowedMethods": ["PUT", "GET", "HEAD"],
      "AllowedHeaders": ["*"],
      "ExposeHeaders": ["ETag"],
      "MaxAgeSeconds": 3000
    }
  ]
}
EOF
aws s3api put-bucket-cors --bucket "$BUCKET" --cors-configuration file://cors.json

aws iam create-role --role-name $ROLE --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
aws iam attach-role-policy --role-name $ROLE --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole

cat > policy.json <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "S3Media",
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject"],
      "Resource": "arn:aws:s3:::$BUCKET/*"
    },
    {
      "Sid": "Transcribe",
      "Effect": "Allow",
      "Action": ["transcribe:StartTranscriptionJob", "transcribe:GetTranscriptionJob"],
      "Resource": "*"
    },
    {
      "Sid": "Bedrock",
      "Effect": "Allow",
      "Action": ["bedrock:InvokeModel"],
      "Resource": [
        "arn:aws:bedrock:*::foundation-model/*",
        "arn:aws:bedrock:*:$ACCOUNT:inference-profile/*"
      ]
    }
  ]
}
EOF
aws iam put-role-policy --role-name $ROLE --policy-name andaaz-se-access --policy-document file://policy.json
sleep 10

zip -j function.zip lambda_function.py
aws lambda create-function --function-name $FN --region "$REGION" \
  --runtime python3.12 --handler lambda_function.lambda_handler \
  --role arn:aws:iam::$ACCOUNT:role/$ROLE --zip-file fileb://function.zip \
  --timeout 60 --memory-size 256 \
  --environment "Variables={BUCKET=$BUCKET,LOCAL_MOCK=false,BEDROCK_MODEL_ID=$MODEL}"

aws lambda create-function-url-config --function-name $FN --region "$REGION" --auth-type NONE \
  --cors '{"AllowOrigins":["*"],"AllowMethods":["GET","POST"],"AllowHeaders":["content-type"],"MaxAge":3600}' \
  --query FunctionUrl --output text
aws lambda add-permission --function-name $FN --region "$REGION" --statement-id url-invoke \
  --action lambda:InvokeFunctionUrl --principal "*" --function-url-auth-type NONE
aws lambda add-permission --function-name $FN --region "$REGION" --statement-id url-invoke-fn \
  --action lambda:InvokeFunction --principal "*" --invoked-via-function-url

echo "Put the Function URL above into frontend/.env as VITE_API_URL (no trailing slash)"
