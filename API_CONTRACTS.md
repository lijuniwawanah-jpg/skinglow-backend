# SkinSightAI Backend API Contracts

## Authentication & Profile
- `POST /auth/register` — register customer (`email`, `password`, `name`, `phone`, `address`, optional `referral_code`, `promo_code`, `click_token`)
- `POST /auth/login` — returns `access_token`, `refresh_token`, `user` (with `promoter_status` if promoter)
- `POST /auth/refresh`, `POST /auth/logout`, `POST /auth/change-password`
- `POST /auth/forgot-password`, `POST /auth/reset-password`, `POST /auth/verify-email`, `POST /auth/resend-verification`
- `DELETE /auth/delete-account`, `POST /auth/deactivate-account`, `POST /auth/restore-account`
- `GET /users/me`, `PUT /users/me`, `POST /users/profile/image`, `GET /users/profile/image`, `DELETE /users/profile/image`, `GET /user/stats`

## Skin Analysis, Weather & AI Chat
- `POST /analyze`, `GET /analyses`, `GET /analyses/{analysis_id}`, `POST /analyze-with-questionnaire`, `GET /analyze/debug/{analysis_id}`
- `POST /chat`, `GET /chat/history`, `DELETE /chat/history`
- `GET /weather/{lat}/{lon}`, `GET /sunscreen/{uv_index}`, `GET /location/{lat}/{lon}`

## Ingredient Scanner
- `GET /scanner/ingredients`
- `POST /scanner/analyze` (`raw_text`, `barcode`, `product_name`, `skin_type`)
- `POST /scanner/analyze-image` (multipart `file` + optional `extracted_text`, `product_name`, `skin_type`)
- `GET /scanner/history`, `GET /scanner/history/{scan_id}`

## Store & Orders
- `GET /stores`, `GET /products` (`category`, `skin_type`, `search`, `min_price`, `max_price`), `GET /products/categories`, `GET /products/{product_id}`, `POST /products/{product_id}/reviews`
- `POST /orders`, `GET /orders`, `GET /orders/{order_id}`

## Subscriptions, Payments & Commissions
- `GET /subscriptions/plans`, `GET /subscriptions/me`, `POST /subscriptions/checkout`, `POST /subscriptions/verify-play`
- `POST /payments/webhook/{provider}`, `GET /payments/history`
- `GET /commissions/me`

## Promoter & Referral Attribution
- `POST /promoters/register`, `GET /promoters/status`, `GET /promoters/me`, `PUT /promoters/me`
- `GET /promoters/dashboard`, `GET /promoters/links`, `POST /promoters/promo-codes`, `GET /promoters/referrals`, `GET /promoters/analytics`
- `GET /r/{code}` (click tracking + Store/APK landing page)
- `POST /attribution/install`, `POST /attribution/bind-user`

## Withdrawals & Notifications (In-App DB)
- `GET /withdrawals/accounts`, `POST /withdrawals/accounts`, `GET /withdrawals/me`, `POST /withdrawals/request`
- `GET /notifications`, `GET /notifications/unread-count`, `PATCH /notifications/{id}/read`, `PATCH /notifications/read-all`

## Admin Dashboard APIs (`/admin/*`, Admin JWT required)
- `GET /admin/overview`, `GET /admin/audit-logs`
- `GET /admin/users`, `PATCH /admin/users/{id}/role`, `POST /admin/users/{id}/suspend`, `POST /admin/users/{id}/restore`
- `GET /admin/promoters`, `POST /admin/promoters/{id}/approve`, `POST /admin/promoters/{id}/reject`, `POST /admin/promoters/{id}/suspend`
- `GET /admin/commission-rules`, `POST /admin/commission-rules`, `GET /admin/commissions`, `POST /admin/commissions/{id}/{approve|reject|reverse}`
- `GET /admin/payments`, `POST /admin/payments/{id}/refund`
- `GET /admin/withdrawals`, `POST /admin/withdrawals/{id}/approve`, `POST /admin/withdrawals/{id}/reject`, `POST /admin/withdrawals/{id}/mark-paid`
- `GET /admin/stores`, `POST /admin/stores`, `GET /admin/products`, `POST /admin/products`, `PUT /admin/products/{id}`, `DELETE /admin/products/{id}`, `GET /admin/orders`
