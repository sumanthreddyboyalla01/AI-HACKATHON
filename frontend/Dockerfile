FROM node:26-alpine3.24 AS builder
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
ENV NEXT_TELEMETRY_DISABLED=1 CONTAINER_BUILD=1
RUN npm run build

FROM alpine:3.24 AS runner
RUN apk upgrade --no-cache && apk add --no-cache libstdc++ ca-certificates && \
    addgroup -g 10001 -S appgroup && adduser -S -u 10001 -G appgroup appuser
WORKDIR /app
ENV NODE_ENV=production PORT=3000 HOSTNAME=0.0.0.0 NEXT_TELEMETRY_DISABLED=1
COPY --from=builder /usr/local/bin/node /usr/local/bin/node
COPY --from=builder /app/.next/standalone ./
COPY --from=builder /app/.next/static ./.next/static
COPY --from=builder /app/public ./public
USER appuser
EXPOSE 3000
CMD ["node", "server.js"]
