# apps/dashboard/views.py
import datetime
from django.contrib.auth import logout
from django.contrib import messages
from django.shortcuts import redirect, render, get_object_or_404
from django.db.models import Q, Count, Subquery, Avg
from apps.account.models import User, Sender, Receiver, House_Renter
from .models import House, Payment, Message
from django.views.decorators.http import require_POST

def logout_view(request):
    request.session.flush()
    
    messages.success(request, 'You have been logged out successfully.')
    
    return redirect('account:login')

def home(request):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')
    
    user = User.objects.get(id=request.session['user_id'])
    
    houses = House.objects.filter(availability_status='Available')
    
    query = request.GET.get('q')
    gender_filter = request.GET.get('gender')
    
    if query:
        houses = houses.filter(
            Q(address__icontains=query) | 
            Q(owner__username__icontains=query)
        )
        
    if gender_filter and gender_filter != 'Any':
        houses = houses.filter(
            Q(gender=gender_filter) | Q(gender='Any')
        )

    # NEW: Get a list of House IDs the user is currently renting
    rented_house_ids = list(
        House_Renter.objects.filter(user=user, status='Active').values_list('house_id', flat=True)
    )
    
    context = {
        'username': user.username,
        'houses': houses,
        'query': query,
        'gender_filter': gender_filter,
        'rented_house_ids': rented_house_ids, # <-- Pass to template
    }
    return render(request, 'dashboard/home.html', context)

def payment(request, house_id):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')
    
    user = User.objects.get(id=request.session['user_id'])
    house = get_object_or_404(House, id=house_id)

    # 1. Check if they own it
    if house.owner.id == user.id:
        messages.error(request, "You cannot rent your own house.")
        return redirect('dashboard:home')

    # 2. NEW CHECK: Are they already renting this house?
    already_renting = House_Renter.objects.filter(
        user=user, 
        house=house, 
        status='Active'
    ).exists()

    if already_renting:
        messages.info(request, "You are already renting this house!")
        return redirect('dashboard:house_detail', house_id=house.id)

    if request.method == 'POST':
        method = request.POST.get('payment_method')
        
        if not method:
            messages.error(request, "Please select a payment method.")
        else:
            sender, _ = Sender.objects.get_or_create(user=user)
            receiver, _ = Receiver.objects.get_or_create(user=house.owner)
            
            Payment.objects.create(
                sender=sender,
                receiver=receiver,
                house=house,
                transaction_method=method
            )
            House_Renter.objects.create(
                user=user,
                house=house,
                date_entered=datetime.date.today(),
                status='Active'
            )
            messages.success(request, f"Successfully paid for {house.address}!")
            return redirect('dashboard:home')

    context = {
        'username': user.username,
        'house': house,
    }
    return render(request, 'dashboard/payment.html', context)

def add_house(request):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')
    
    user = User.objects.get(id=request.session['user_id'])

    if request.method == 'POST':
        address = request.POST.get('address')
        price = request.POST.get('price')
        description = request.POST.get('description')
        gender = request.POST.get('gender')
        rooms = request.POST.get('rooms')
        
        # 1. Get the coordinates from the hidden inputs
        latitude = request.POST.get('latitude')
        longitude = request.POST.get('longitude')

        if not address or not price or not description or not rooms:
            messages.error(request, 'Please fill in all required fields.')
            return render(request, 'dashboard/add_house.html')

        # 2. Format the location for django-map-location
        # If the user didn't click the map or use GPS, set it to None
        location_data = None
        if latitude and longitude:
            # The package expects a string formatted as "lat,lng"
            location_data = f"{latitude},{longitude}"

        # 3. Save to database
        House.objects.create(
            owner=user,
            address=address,
            price=price,
            description=description,
            gender=gender,
            rooms=rooms,
            availability_status='Available',
            location=location_data  # Pass the formatted string here
        )

        messages.success(request, 'House added successfully!')
        return redirect('dashboard:home')

    return render(request, 'dashboard/add_house.html')
def inbox(request, active_user_id=None):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')

    user = User.objects.get(id=request.session['user_id'])
    sender = user.get_or_create_sender()
    receiver = user.get_or_create_receiver()

    all_messages = Message.objects.filter(
        Q(sender=sender) | Q(receiver=receiver)
    ).select_related('sender__user', 'receiver__user').order_by('date_sent')

    conversations = {}
    for msg in all_messages:
        other_user = msg.receiver.user if msg.sender == sender else msg.sender.user
        
        if other_user.id not in conversations:
            conversations[other_user.id] = {
                'user': other_user,
                'last_message': msg,
                'messages': []
            }
        
        conversations[other_user.id]['messages'].append(msg)
        conversations[other_user.id]['last_message'] = msg

    active_conversation = None
    if active_user_id and int(active_user_id) in conversations:
        active_conversation = conversations[int(active_user_id)]

    context = {
        'user': user,
        'username': user.username,
        'conversations': conversations.values(),
        'active_conversation': active_conversation,
        'active_user_id': int(active_user_id) if active_user_id else None,
    }
    return render(request, 'dashboard/inbox.html', context)

def send_message(request):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')

    user = User.objects.get(id=request.session['user_id'])

    if request.method == 'POST':
        receiver_username = request.POST.get('receiver_username')
        description = request.POST.get('description')
        
        active_user_id = request.POST.get('active_user_id') 

        if receiver_username:
            try:
                receiver_user = User.objects.get(username=receiver_username)
                if receiver_user.id == user.id:
                    messages.error(request, 'You cannot message yourself.')
                    return redirect('dashboard:inbox')
                
                active_user_id = receiver_user.id
            except User.DoesNotExist:
                messages.error(request, f'User "{receiver_username}" not found.')
                return redirect('dashboard:inbox')

        if not description:
            messages.error(request, 'Message cannot be empty.')
            return redirect('dashboard:inbox')
            
        if not active_user_id:
             messages.error(request, 'No recipient selected.')
             return redirect('dashboard:inbox')

        receiver_user = User.objects.get(id=active_user_id)
        sender = user.get_or_create_sender()
        receiver = receiver_user.get_or_create_receiver()

        Message.objects.create(
            sender=sender,
            receiver=receiver,
            description=description,
        )
        return redirect('dashboard:inbox_with_user', active_user_id=active_user_id)

    return redirect('dashboard:inbox')

def owner_houses(request):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')

    # --- Safe session lookup: user may have been deleted ---
    try:
        current_user = User.objects.get(id=request.session['user_id'])
    except User.DoesNotExist:
        request.session.flush()
        messages.error(request, 'User not found. Please login again.')
        return redirect('account:login')

    owners = (
        User.objects
        .filter(houses__isnull=False)          # INNER JOIN
        .prefetch_related('houses')
        .annotate(house_count=Count('houses'))  # GROUP BY
        .order_by('username')
    )

    # --- Build the list; gracefully handle owners whose houses list is empty ---
    owner_list = []
    for owner in owners:
        houses = list(owner.houses.all().order_by('address'))
        # Defensive guard: skip owners with no houses (shouldn't happen with
        # the INNER JOIN, but keeps the template 100% safe if data is odd)
        if not houses:
            continue
        owner_list.append({
            'username': owner.username or 'Unknown',
            'email': owner.email or '',
            'house_count': len(houses),
            'houses': houses,
        })

    # --- Explicit empty flag for the template ---
    context = {
        'owners': owner_list,
        'has_owners': bool(owner_list),
        'username': current_user.username,
    }
    print(owners.query)
    return render(request, 'dashboard/owner_houses.html', context)

def renter_houses(request):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')

    try:
        user = User.objects.get(id=request.session['user_id'])
    except User.DoesNotExist:
        request.session.flush()
        messages.error(request, 'User not found. Please login again.')
        return redirect('account:login')

    # --- Read the filter from the query string ---
    #   ?filter=all        -> every renter-house pair (global JOIN report)
    #   ?filter=mine       -> rentals where I am the renter
    #   ?filter=my_house   -> rentals on houses I own
    filter_mode = request.GET.get('filter', 'all')

    # Base queryset: select_related keeps the INNER JOINs in the SQL
    rentals = (
        House_Renter.objects
        .select_related('user', 'house', 'house__owner')  # JOIN User + House + owner User
    )

    if filter_mode == 'mine':
        # WHERE on the joined user table -> still a JOIN
        rentals = rentals.filter(user=user)
    elif filter_mode == 'my_house':
        # WHERE on the joined house table -> forces the House JOIN
        rentals = rentals.filter(house__owner=user)
    # 'all' -> no extra filter, returns every joined pair

    rentals = rentals.order_by('user__username', '-date_entered')

    # Group by renter
    renters = {}
    for rental in rentals:
        uid = rental.user.id
        if uid not in renters:
            renters[uid] = {
                'username': rental.user.username,
                'email': rental.user.email,
                'is_me': rental.user.id == user.id,
                'rentals': [],
            }
        renters[uid]['rentals'].append({
            'rental_id': rental.id,  # <-- ADD THIS LINE
            'address': rental.house.address,
            'price': rental.house.price,
            'date_entered': rental.date_entered,
            'status': rental.status,
            'house_owner': rental.house.owner.username,
            'is_my_house': rental.house.owner_id == user.id,
        })
    context = {
        'username': user.username,
        'renters': renters.values(),
        'filter_mode': filter_mode,
        'has_renters': bool(renters),
    }
    print(rentals.query)
    return render(request, 'dashboard/renter_houses.html', context)

def transaction_history(request):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')

    user = User.objects.get(id=request.session['user_id'])

    my_related_houses = (
        House.objects
        .filter(
            Q(house_renter__user=user) |  # Houses I rent
            Q(owner=user)                 # Houses I own
        )
        .values('id')
    )

    payments = (
        Payment.objects
        .filter(
            # This translates to: WHERE house_id IN (SELECT id FROM...)
            house_id__in=Subquery(my_related_houses) 
        )
        .select_related('house', 'sender__user', 'receiver__user')
        .order_by('-transaction_date')
    )

    transactions = [
        {
            'id': p.id,
            'date': p.transaction_date,
            'method': p.transaction_method,
            'house_address': p.house.address,
            'price': p.house.price,
            'sender': p.sender.user.username,
            'receiver': p.receiver.user.username,
        }
        for p in payments
    ]

    print(payments.query)  # Debug: print the SQL query to the console

    return render(request, 'dashboard/transaction_history.html', {
        'username': user.username,
        'transactions': transactions,
    })

def house_detail(request, house_id):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')
    
    user = User.objects.get(id=request.session['user_id'])
    house = get_object_or_404(House, id=house_id)

    # --- 1. Extract lat/lng for the map ---
    lat, lng = None, None
    if house.location:
        try:
            # The LocationField stores data as a string "lat,lng"
            coords = str(house.location).split(',')
            if len(coords) == 2:
                lat = coords[0].strip()
                lng = coords[1].strip()
        except Exception:
            pass

    # --- 2. Check if the current user is already renting ---
    is_renting = House_Renter.objects.filter(
        user=user, 
        house=house, 
        status='Active'
    ).exists()

    context = {
        'username': user.username,
        'house': house,
        'lat': lat,         # <-- This was missing!
        'lng': lng,         # <-- This was missing!
        'is_owner': house.owner.id == user.id,
        'is_renting': is_renting,
    }
    return render(request, 'dashboard/house_detail.html', context)

def edit_house(request, house_id):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')
    
    user = User.objects.get(id=request.session['user_id'])
    house = get_object_or_404(House, id=house_id)

    # Security check: Only the owner can edit
    if house.owner.id != user.id:
        messages.error(request, "You do not have permission to edit this house.")
        return redirect('dashboard:home')

    # Parse existing location string ("lat,lng") into separate variables for the map
    current_lat, current_lng = '', ''
    if house.location:
        try:
            coords = str(house.location).split(',')
            if len(coords) == 2:
                current_lat = coords[0].strip()
                current_lng = coords[1].strip()
        except Exception:
            pass

    if request.method == 'POST':
        address = request.POST.get('address')
        price = request.POST.get('price')
        description = request.POST.get('description')
        gender = request.POST.get('gender')
        rooms = request.POST.get('rooms')
        
        latitude = request.POST.get('latitude')
        longitude = request.POST.get('longitude')

        if not address or not price or not description or not rooms:
            messages.error(request, 'Please fill in all required fields.')
        else:
            # Reformat location
            location_data = None
            if latitude and longitude:
                location_data = f"{latitude},{longitude}"

            # Update the house object
            house.address = address
            house.price = price
            house.description = description
            house.gender = gender
            house.rooms = rooms
            if location_data:
                house.location = location_data
            
            house.save()

            messages.success(request, f"Successfully updated {house.address}!")
            return redirect('dashboard:house_detail', house_id=house.id)

    context = {
        'username': user.username,
        'house': house,
        'current_lat': current_lat,
        'current_lng': current_lng,
    }
    return render(request, 'dashboard/edit_house.html', context)

@require_POST
def end_lease(request, rental_id):
    if 'user_id' not in request.session:
        messages.error(request, 'Please login first.')
        return redirect('account:login')
    
    user = User.objects.get(id=request.session['user_id'])
    rental = get_object_or_404(House_Renter, id=rental_id)

    # Security check: Only the owner of the house can end the lease
    if rental.house.owner.id != user.id:
        messages.error(request, "You do not have permission to end this lease.")
        return redirect('dashboard:home')

    # Update the status to Inactive
    rental.status = 'Inactive'
    rental.save()

    # Optionally: Make the house available again if there are no more active renters
    active_renters = House_Renter.objects.filter(house=rental.house, status='Active').count()
    if active_renters == 0:
        rental.house.availability_status = 'Available'
        rental.house.save()

    messages.success(request, f"Successfully ended the lease for {rental.user.username}.")
    return redirect('dashboard:renter_houses') # Redirect back to the list