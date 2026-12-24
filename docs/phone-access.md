# Phone access

Phones on the same Wi-Fi can use Pantry Lens on your Mac. The Mac does the work, so it must stay awake with Pantry Lens open.

## Turn it on

1. Stop Pantry Lens if it is running.
2. Open `Start Pantry Lens for Phones.command`. If macOS asks whether Python may accept incoming connections, choose Allow.
3. On the Mac page, choose **Phones**.

## Connect a phone

1. **Install the certificate, once per phone.** Under Phones, save the certificate and send it to the phone with AirDrop or a cable.
   - iPhone: Settings, Profile Downloaded, Install. Then General, About, Certificate Trust Settings, and turn it on.
   - Android: search Settings for "CA certificate" and choose the file.
2. Choose **Connect** beside a name. Point the phone's camera at the code and open the link.
3. Tap **Connect** on the phone.

Your own phone shares the products on the Mac. Each other person has separate products and photos.

If the link does not open, check the Wi-Fi first. Guest networks often block devices from reaching each other. Some Android phones cannot find a Mac by name, so the dialog also offers a numeric address. If the Mac joins another network, start Pantry Lens again.

## What is protected

- Without a session, a phone can load only the connect page. All data routes refuse it.
- A code works once and expires after 10 minutes. A session ends after 90 days without use.
- Codes and sessions are stored as hashes. The cookie is not readable by scripts and is sent only over HTTPS.
- Only the Mac can add people, create codes and disconnect phones.
- The server uses one private network address. It does not start on a public one.
- The certificate authority is created on the Mac. It is limited to the Mac's name and private addresses, so it cannot vouch for other websites.

## What is not protected

- The owner of the Mac can open every person's files. They are not encrypted beyond FileVault.
- Any program or account on the Mac itself can open the local page without signing in.
- There are no rate limits or storage quotas, so connect only people you trust.
- There are no automatic backups. Files are in `local/`.
- Do not forward the port to the internet. Use outside the home needs separate work.

## Remove access

**Disconnect** signs one phone out at once. **Delete** also erases that person's products and photos. To remove the certificate from an iPhone, open Settings, General, VPN & Device Management.
